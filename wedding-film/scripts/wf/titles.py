"""Fusion title comps (.comp text files), editable on the Fusion page. Standard library only.
Ported from the source wedding's title generator (proven there: comps rendered on V3 over the picture).

Each comp is width x height at the timeline rate with a transparent canvas, so on V3 it plays over the picture.
Layers: Text+ (font, size, tracking, colour, optional soft shadow) -> Blur -> Transform (drift / scale) ->
Merge (Blend = opacity). Animation uses eased Bezier keys, so it can be retimed by hand.

Titles spec (JSON), one entry per title:
  [{"id": "names", "t": 39.0, "dur": 6.0,
    "color": [1.0, 0.965, 0.915], "shadow": true,
    "lines": [{"text": "<first name> & <first name>", "font": "<family>", "style": "Regular", "size": 0.09,
               "x": 0.5, "y": 0.55, "tracking": 1.08, "in": [0.0, 1.6], "out": [4.6, 6.0],
               "blur_in": 6.0, "drift": [0.0, -0.01]}]}]
  times inside a title are seconds from its start. Colour, size and position are chosen from the shot underneath
  (keep away from faces and busy areas); fonts must be installed per user and Resolve restarted.

    python scripts/wfrun.py titles --config c.toml --spec titles.json      -> <work>/titles/<id>.comp + titles.json
"""
import json
import os

from . import config as wfconfig


def lua(v):
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (tuple, list)):
        return "{ " + ", ".join(lua(x) for x in v) + " }"
    return repr(round(float(v), 6)) if isinstance(v, float) else str(v)


class Comp:
    def __init__(self, dur, w=1920, h=1080, fps=25):
        self.dur, self.W, self.H, self.fps = dur, w, h, fps
        self.tools, self.order, self.n = {}, [], 0
        self.last = self.add("Background", "Canvas", Width=w, Height=h, UseFrameFormatSettings=0,
                             TopLeftRed=0.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=0.0)

    def uid(self, base):
        self.n += 1
        return "%s%d" % (base, self.n)

    def add(self, kind, name, **inputs):
        self.tools[name] = (kind, inputs)
        self.order.append(name)
        return name

    def spline(self, keys):
        name = self.uid("Spline")
        ks = sorted(keys)
        parts = []
        for i, (t, v) in enumerate(ks):
            h = []
            if i > 0:
                h.append("LH = { %.3f, %s }" % (t - (t - ks[i - 1][0]) / 3, v))
            if i < len(ks) - 1:
                h.append("RH = { %.3f, %s }" % (t + (ks[i + 1][0] - t) / 3, v))
            parts.append("[%s] = { %s, %s%sFlags = { Linear = false } }" % (t, v, ", ".join(h), ", " if h else ""))
        self.tools[name] = ("BezierSpline", {"__raw": "KeyFrames = { " + ", ".join(parts) + " }"})
        self.order.append(name)
        return ("@", name, "Value")

    def path(self, xkeys, ykeys):
        name = self.uid("Path")
        self.tools[name] = ("XYPath", {"X": self.spline(xkeys), "Y": self.spline(ykeys), "__attr": 'DrawMode = "ModifyOnly"'})
        self.order.append(name)
        return ("@", name, "Value")

    def val(self, v):
        return self.spline(v) if isinstance(v, list) else v

    def merge(self, fg, opacity):
        m = self.add("Merge", self.uid("Merge"), Background=("@", self.last, "Output"), Foreground=("@", fg, "Output"),
                     Blend=self.val(opacity))
        self.last = m
        return m

    def text(self, txt, font, size, center, opacity, style="Regular", tracking=1.0, blur=None, drift=None, color=(1, 1, 1), shadow=True):
        t = self.add("TextPlus", self.uid("Text"), Width=self.W, Height=self.H, UseFrameFormatSettings=0, StyledText=txt,
                     Font=font, Style=style, Size=size, CharacterSpacing=self.val(tracking),
                     Red1=float(color[0]), Green1=float(color[1]), Blue1=float(color[2]))
        if shadow:
            self.tools[t][1].update({"Enabled3": 1, "Red3": 0.0, "Green3": 0.0, "Blue3": 0.0, "Alpha3": 0.45,
                                     "Softness3": 4.0, "Offset3": (0.0, -0.002)})
        node = t
        if blur is not None:
            node = self.add("Blur", self.uid("Blur"), Input=("@", node, "Output"), XBlurSize=self.val(blur))
        xf = {"Input": ("@", node, "Output")}
        if drift:
            dx, dy, prog = drift
            xf["Center"] = self.path([(f, center[0] + dx * (1 - q)) for f, q in prog], [(f, center[1] + dy * (1 - q)) for f, q in prog])
        else:
            xf["Center"] = center
        node = self.add("Transform", self.uid("Move"), **xf)
        return self.merge(node, opacity)

    def text_out(self):
        self.add("MediaOut", "MediaOut1", Index="0", Input=("@", self.last, "Output"))
        lines = ["Composition {", "\tCurrentTime = 0,", "\tRenderRange = { 0, %d }," % (self.dur - 1),
                 "\tGlobalRange = { 0, %d }," % (self.dur - 1), "\tCurrentID = 1,", "\tPlaybackUpdateMode = 0,", "\tTools = {"]
        for name in self.order:
            kind, inputs = self.tools[name]
            body = []
            for k, v in inputs.items():
                if k == "__raw":
                    body.append("\t\t\t" + v)
                elif k == "__attr":
                    pass
                elif isinstance(v, tuple) and v and v[0] == "@":
                    body.append('\t\t\t\t%s = Input { SourceOp = "%s", Source = "%s", },' % (k, v[1], v[2]))
                else:
                    body.append("\t\t\t\t%s = Input { Value = %s, }," % (k, lua(v)))
            if kind == "BezierSpline":
                lines.append("\t\t%s = BezierSpline { SplineColor = { Red = 220, Green = 200, Blue = 120 }," % name)
                lines += body
                lines.append("\t\t},")
            else:
                attr = inputs.get("__attr")
                lines.append("\t\t%s = %s {%s" % (name, kind, (" %s," % attr) if attr else ""))
                lines += ["\t\t\tInputs = {"] + body + ["\t\t\t},", "\t\t},"]
        lines += ["\t},", "\tPrefs = { Comp = { FrameFormat = { Width = %d, Height = %d, Rate = %s, GuideRatio = 1.77778 }, }, }," % (self.W, self.H, self.fps), "}"]
        return "\n".join(lines)


def build(cfg, spec):
    fps = cfg["resolve"]["timeline_fps"]
    out_dir = wfconfig.work_path(cfg, "titles")
    os.makedirs(out_dir, exist_ok=True)
    timing = []
    for t in spec:
        dur = int(round(t["dur"] * fps))
        c = Comp(dur, cfg["resolve"]["width"], cfg["resolve"]["height"], fps)
        color = t.get("color", [1.0, 0.965, 0.915])
        for ln in t["lines"]:
            i0, i1 = (int(round(x * fps)) for x in ln.get("in", [0, 1.2]))
            o0, o1 = (int(round(x * fps)) for x in ln.get("out", [t["dur"] - 1.2, t["dur"]]))
            opacity = [(i0, 0.0), (i1, 1.0), (o0, 1.0), (o1, 0.0)]
            blur = [(i0, ln["blur_in"]), (i1, 0.0)] if ln.get("blur_in") else None
            drift = (ln["drift"][0], ln["drift"][1], [(i0, 0.0), (i1, 1.0)]) if ln.get("drift") else None
            c.text(ln["text"], ln["font"], ln.get("size", 0.08), (ln.get("x", 0.5), ln.get("y", 0.5)), opacity, ln.get("style", "Regular"),
                   ln.get("tracking", 1.0), blur, drift, color, t.get("shadow", True))
        path = os.path.join(out_dir, "%s.comp" % t["id"])
        with open(path, "w", encoding="utf-8") as f:
            f.write(c.text_out())
        timing.append({"id": t["id"], "t": t["t"], "dur": dur, "comp": os.path.abspath(path),
                       "fonts": sorted({ln["font"] for ln in t["lines"]})})
    with open(os.path.join(out_dir, "titles.json"), "w", encoding="utf-8") as f:
        json.dump(timing, f, ensure_ascii=False, indent=1)
    return timing


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Write Fusion title comps from a spec")
    ap.add_argument("--config", required=True)
    ap.add_argument("--spec", required=True)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    with open(a.spec, encoding="utf-8") as f:
        timing = build(cfg, json.load(f))
    for t in timing:
        print("%s at %.2f s, %d fr, fonts %s -> %s" % (t["id"], t["t"], t["dur"], t["fonts"], t["comp"]))
