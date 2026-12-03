import json, subprocess, sys, os
import numpy as np

D = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]
FPS, W, H = 30, 1080, 1920

def load(v):
    w = json.load(open(f"{D}/{v}.mov.words.json"))
    db = np.load(f"{D}/{v}.mov.db.npy")
    if v == "d2":   # very quiet mic: use voice-activity detector instead of loudness
        quiet = np.load(f"{D}/{v}.mov.vadquiet.npy")
    else:
        quiet = db < np.percentile(db, 10) + 12
    return dict(words=w, quiet=quiet)

SRC = {v: load(v) for v in ["v1", "v2", "v4", "d1", "d2"]}

def runs(mask, lo, hi, minlen):
    out, i = [], max(0, lo)
    hi = min(hi, len(mask))
    while i < hi:
        if mask[i]:
            j = i
            while j < hi and mask[j]: j += 1
            if j - i >= minlen: out.append((i, j))
            i = j
        else: i += 1
    return out

def snap_range(v, i0, i1):
    s = SRC[v]; w = s["words"]; q = s["quiet"]; n = len(q)
    mid0 = int((w[i0][0] + w[i0][1]) / 2 * 100)
    mid1 = int((w[i1][0] + w[i1][1]) / 2 * 100)
    r = runs(q, mid0 - 60, mid0, 5)
    t0 = (r[-1][1] / 100 - 0.03) if r else max(0, w[i0][0] - 0.03)
    r = runs(q, max(mid1, int((w[i1][1] - 0.05) * 100)), mid1 + 80, 5)
    t1 = (r[0][0] / 100 + 0.05) if r else min(n / 100, w[i1][1] + 0.05)
    return t0, t1

def compress(v, t0, t1, maxgap=0.20, keep=0.05):
    q = SRC[v]["quiet"]; parts, cur = [], t0
    for (i, j) in runs(q, int(t0 * 100) + 3, int(t1 * 100) - 3, int(maxgap * 100)):
        parts.append((cur, i / 100 + keep)); cur = j / 100 - keep
    parts.append((cur, t1))
    return parts

FIX = {("v4", 3): "tiñéndote", ("v4", 18): "cubre canas,", ("v4", 26): "TikTok.",
       ("v1", 18): "TikTok.", ("v1", 24): "unas", ("v4", 14): "el", ("d1", 14): "Vayan", ("d1", 15): "", ("d1", 20): "TikTok."}
HL = {"cinco", "minutos", "canas", "negro", "tiktok", "hombres", "mujeres", "espectacular", "claro",
      "colores", "demostración", "súper", "chévere", "tiñéndote", "resultado", "diez", "encantó",
      "carrito", "manchas", "perfil", "proceso", "quita", "bueno"}

def word_text(v, k): return FIX.get((v, k), SRC[v]["words"][k][2].strip())

def P(v, i0, i1, label=None, over=None, start=None):
    """speech piece: words i0..i1 of clip v. over='v3' shows the 1s 'antes' clip stretched under that audio."""
    t0, t1 = snap_range(v, i0, i1)
    if start is not None: t0 = start
    return dict(v=v, words=(i0, i1), parts=compress(v, t0, t1), label=label, over=over)

ANTES = lambda: P("v1", 60, 65, "ANTES", over="v3")          # "Tengo el cabello algo claro ahorita" over brown hair
PROCESO = lambda: [P("d2", 0, 5, "PROCESO"), P("d2", 7, 26, "PROCESO")]   # drops "Pues,"
DESPUES = lambda: [P("d1", 4, 13, "DESPUÉS"), P("d1", 14, 26, "CTA")]    # drops "Bueno, chicos y chicas"

PLANS = {
  "A_principal": [P("v4", 0, 7, "HOOK"), P("v4", 8, 18), P("v1", 33, 38),
                  ANTES(), *PROCESO(), *DESPUES()],
  "B_version_larga": [P("v1", 19, 25, "HOOK"), P("v1", 9, 18), P("v1", 26, 28), P("v1", 30, 51),
                      ANTES(), *PROCESO(), *DESPUES()],
  "C_demostracion": [P("v2", 4, 11, "HOOK"), P("v2", 12, 16), P("v2", 21, 38), P("v2", 43, 50, start=20.55),
                     P("v2", 51, 53), P("v2", 55, 61), ANTES(), PROCESO()[0], *DESPUES()],
}
HOOKTXT = {"A_principal": "¿CANAS? TIÑE TU CABELLO\\NEN SOLO 5 MINUTOS",
           "B_version_larga": "LO PROBÉ: SHAMPOO QUE\\NTIÑE EN 5 MINUTOS",
           "C_demostracion": "¿FUNCIONA EL SHAMPOO\\NQUE TIÑE EN 5 MIN?"}
TAGTXT = {"ANTES": "ANTES", "PROCESO": "EL PROCESO", "DESPUÉS": "DESPUÉS"}

def ts(t):
    t = max(0, t); return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

VF = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1"
ENC = ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]

def render(name, plan):
    work = f"{D}/work_{name}"; os.makedirs(work, exist_ok=True)
    clips, caps, tags = [], [], []
    tout, idx = 0.0, 0
    for seg in plan:
        v, (i0, i1), parts = seg["v"], seg["words"], seg["parts"]
        seg_start = tout
        offsets, acc = [], tout
        for a, b in parts: offsets.append((a, b, acc)); acc += b - a
        dur = acc - tout
        p = f"{work}/c{idx:03d}.mov"; idx += 1
        fc = "".join(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                     f"afade=t=in:d=0.012,afade=t=out:st={b - a - 0.012:.3f}:d=0.012[a{i}];" for i, (a, b) in enumerate(parts))
        fc += "".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[ao];"
        if seg["over"]:
            vin = ["-i", f"{D}/{seg['over']}.mov"]
            fc += f"[1:v]setpts={dur / 0.967:.4f}*PTS,{VF},trim=duration={dur:.3f},tpad=stop_mode=clone:stop_duration=0.2[vo]"
        else:
            vin = []
            fc += "".join(f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[v{i}];" for i, (a, b) in enumerate(parts))
            fc += "".join(f"[v{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0,{VF}[vo]"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f"{D}/{v}.mov", *vin, "-filter_complex", fc,
                        "-map", "[vo]", "-map", "[ao]", "-t", f"{dur:.3f}", *ENC, p], check=True)
        clips.append(p)
        def m(t):
            for a, b, o in offsets:
                if t < a: return o
                if t <= b: return o + t - a
            return acc
        caps.append([(m(SRC[v]["words"][k][0]), m(SRC[v]["words"][k][1]), word_text(v, k)) for k in range(i0, i1 + 1) if word_text(v, k)])
        if seg["label"]: tags.append((seg["label"], seg_start, acc))
        tout = acc
    # concat
    lst = f"{work}/list.txt"; open(lst, "w").write("".join(f"file '{c}'\n" for c in clips))
    joined = f"{work}/joined.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined], check=True)
    # subtitles
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter ExtraBold,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,3,2,90,150,640,1
Style: Hook,Inter ExtraBold,72,&H00FFFFFF,&H00FFFFFF,&H001F1FE0,&H001F1FE0,1,0,0,0,100,100,0,0,3,18,0,8,80,80,300,1
Style: Tag,Inter ExtraBold,92,&H00000000,&H00000000,&H0000E5FF,&H0000E5FF,1,0,0,0,100,100,2,0,3,20,0,8,80,80,330,1
Style: Cta,Inter ExtraBold,66,&H00FFFFFF,&H00FFFFFF,&H00195CFF,&H00195CFF,1,0,0,0,100,100,0,0,3,20,0,8,80,80,330,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for ws in caps:
        chunks, ch = [], []
        for w_ in ws:
            ch.append(w_)
            if len(ch) == 3 or w_[2][-1] in ",.?!": chunks.append(ch); ch = []
        if ch: chunks.append(ch)
        for ci, c in enumerate(chunks):
            st = c[0][0]
            en = chunks[ci + 1][0][0] if ci + 1 < len(chunks) else c[-1][1] + 0.15
            txt = []
            for _, _, t in c:
                clean = t.strip(",.?¿")
                txt.append(("{\\c&H0000E5FF&}" + clean.upper() + "{\\c&H00FFFFFF&}") if clean.lower() in HL else clean.upper())
            ev.append(f"Dialogue: 1,{ts(st)},{ts(en)},Cap,,0,0,0,,{{\\fad(40,0)}}" + " ".join(txt))
    # merge consecutive identical tags
    merged = []
    for lab, a, b in tags:
        if merged and merged[-1][0] == lab and abs(merged[-1][2] - a) < 0.01: merged[-1][2] = b
        else: merged.append([lab, a, b])
    for lab, a, b in merged:
        if lab == "HOOK":
            ev.append(f"Dialogue: 2,{ts(0)},{ts(max(b, 2.8))},Hook,,0,0,0,,{{\\fad(0,150)}}{HOOKTXT[name]}")
        elif lab == "CTA":
            ev.append(f"Dialogue: 2,{ts(a)},{ts(b + 0.5)},Cta,,0,0,0,,{{\\fad(120,0)}}TOCA EL CARRITO NARANJA\\NY PÍDELO HOY")
        else:
            ev.append(f"Dialogue: 2,{ts(a)},{ts(b)},Tag,,0,0,0,,{TAGTXT[lab]}")
    ass = f"{work}/subs.ass"; open(ass, "w").write(hdr + "\n".join(ev) + "\n")
    final = f"{OUT}/{name}.mp4"
    # hold last frame 0.5s so the CTA can be read
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", joined,
        "-vf", f"tpad=stop_mode=clone:stop_duration=0.5,ass={ass}",
        "-af", "highpass=f=80,apad=pad_dur=0.5,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", final], check=True)
    rep = [f"### {name}  (duración final ≈ {tout + 0.5:.0f} s)"]
    for seg in plan:
        v, (i0, i1) = seg["v"], seg["words"]
        txt = " ".join(word_text(v, k) for k in range(i0, i1 + 1) if word_text(v, k))
        extra = f" — pausas internas recortadas: {len(seg['parts']) - 1}" if len(seg["parts"]) > 1 else ""
        over = " (audio sobre el clip ANTES en cámara lenta)" if seg["over"] else ""
        rep.append(f"- {v} {seg['parts'][0][0]:.2f}–{seg['parts'][-1][1]:.2f}s: “{txt}”{over}{extra}")
    return tout, "\n".join(rep)

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    reps = []
    for name in (sys.argv[2:] or PLANS):
        d, r = render(name, PLANS[name]); print(name, round(d, 2), flush=True); reps.append(r)
    open(f"{D}/cuts_report.md", "w").write("\n\n".join(reps))
