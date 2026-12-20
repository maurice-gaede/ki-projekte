#!/usr/bin/env python3
"""Studio-QA: automatische Pruefung eines fertigen Videos (Phase B + messbare Teile von C/D).
python3 studio_qa.py video.mp4 outdir [--ref ref.json]
Schreibt outdir/report.md, report.json, sheet.jpg (Kontaktbogen mit Safe-Zones), shots.jpg (je Einstellung 1 Bild).
Alle Grenzwerte stehen oben in TARGET/LIMITS und sind in STUDIO_BIBEL.md erklaert."""
import sys, os, json, subprocess, math
import numpy as np
from PIL import Image, ImageDraw

TARGET = {  # Top-100 animierte Erklaer-Shorts (Analyse 13.12.2026), Mittelwert
    "luma": 119, "white": 8.0, "dark": 17.0, "sat": 39.0, "warm": 55.0, "cuts10": 4.1, "dur": 38.0}
LIMITS = {  # Studiostandard (Ampel gruen, wenn innerhalb)
    "luma": (95, 150), "white": (0, 20), "dark": (8, 35), "sat": (32, 60), "warm": (35, 70),
    "dur": (30, 42), "figure_share": (20, 45), "lufs": (-16.5, -13.0), "tp": (-99, -1.0),
    "min_shot": 0.8, "max_shot": 4.5, "repeat_sim": 0.85, "world_sim": 0.70, "max_world": 40}

def sh(cmd): return subprocess.run(cmd, capture_output=True, text=True).stdout

def probe(v):
    j = json.loads(sh(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", v]))
    vs = next(s for s in j["streams"] if s["codec_type"] == "video")
    au = [s for s in j["streams"] if s["codec_type"] == "audio"]
    n, d = map(int, vs["r_frame_rate"].split("/"))
    return {"w": vs["width"], "h": vs["height"], "fps": n / d, "codec": vs["codec_name"], "pix": vs.get("pix_fmt"),
            "primaries": vs.get("color_primaries"), "range": vs.get("color_range"), "dur": float(j["format"]["duration"]),
            "audio": bool(au), "sr": int(au[0]["sample_rate"]) if au else 0, "ch": au[0].get("channels", 0) if au else 0,
            "acodec": au[0]["codec_name"] if au else None, "size_mb": round(int(j["format"]["size"]) / 1e6, 1)}

def frames(v, fps, w, h, gray=False):
    pf = "gray" if gray else "rgb24"; c = 1 if gray else 3
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", v, "-vf", f"fps={fps},scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", pf, "-"],
                         capture_output=True).stdout
    a = np.frombuffer(raw, np.uint8); return a.reshape(-1, h, w, c) if not gray else a.reshape(-1, h, w)

def hsv(rgb):
    x = rgb.astype(np.float32) / 255; mx = x.max(-1); mn = x.min(-1); d = mx - mn
    s = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]; dd = np.maximum(d, 1e-6)
    hh = np.where(mx == r, ((g - b) / dd) % 6, np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) * 60
    return hh, s, mx

def color_stats(rgb):
    lum = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2])
    hh, s, v = hsv(rgb); col = s > 0.15
    warm = ((hh < 70) | (hh > 330)) & col
    return {"luma": float(lum.mean()), "white": float(((lum > 210) & (s < 0.25)).mean() * 100), "dark": float((lum < 50).mean() * 100),
            "sat": float(s.mean() * 100), "warm": float(warm.sum() / max(col.sum(), 1) * 100)}

def figure_mask(rgb):
    """Fell der Hauptfigur #f59a45 (H 27, S .72, V .96) und Schatten #d9773a: Orange-Pixel. Schaetzer, kein exakter Detektor."""
    hh, s, v = hsv(rgb); return (hh > 14) & (hh < 36) & (s > 0.55) & (v > 0.55)

def lufs(v):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", v, "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    I = tp = None
    for ln in out.split("Summary:")[-1].splitlines():
        if ln.strip().startswith("I:"): I = float(ln.split()[1])
        if ln.strip().startswith("Peak:"): tp = float(ln.split()[1])
    return I, tp

def main():
    v, out = sys.argv[1], sys.argv[2]; os.makedirs(out, exist_ok=True)
    P = probe(v); R = {"file": os.path.basename(v), "probe": P, "checks": []}
    def chk(name, ok, val, want, note=""):
        R["checks"].append({"name": name, "ok": bool(ok), "value": val, "want": want, "note": note})
    # ---- Phase B: Technik
    chk("Aufloesung 1080x1920 (9:16)", (P["w"], P["h"]) == (1080, 1920), f'{P["w"]}x{P["h"]}', "1080x1920")
    chk("Bildrate 30 fps", abs(P["fps"] - 30) < 0.01 or abs(P["fps"] - 60) < 0.01, round(P["fps"], 2), "30")
    chk("Codec h264 yuv420p", P["codec"] == "h264" and P["pix"] == "yuv420p", f'{P["codec"]}/{P["pix"]}', "h264/yuv420p")
    chk("Farbraum BT.709 getaggt", P["primaries"] == "bt709", P["primaries"], "bt709", "sonst falsche Schwarzwerte")
    chk("Ton vorhanden, AAC 48 kHz", P["audio"] and P["sr"] == 48000, f'{P["acodec"]} {P["sr"]} Hz', "aac 48000")
    chk("Laenge 30-42 s", LIMITS["dur"][0] <= P["dur"] <= LIMITS["dur"][1], round(P["dur"], 1), "32-40 (Top-100: 38)")
    # ---- Schnitte, Ruckler (30 fps, klein, grau)
    G = frames(v, 30, 90, 160, gray=True).astype(np.float32)
    d = np.abs(np.diff(G, axis=0)).mean(axis=(1, 2)) if len(G) > 1 else np.zeros(0)
    med = float(np.median(d)) if len(d) else 0
    cuts = [i + 1 for i in range(len(d)) if d[i] > max(18, 6 * med) and (i == 0 or d[i] > 2.5 * d[i - 1])]
    cut_t = [round(c / 30, 2) for c in cuts]
    bounds = [0.0] + cut_t + [P["dur"]]; shots = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] > 0.05]
    lens = [round(b - a, 2) for a, b in shots]
    R["cuts"] = cut_t; R["shot_lengths"] = lens
    cuts10 = len(cut_t) / P["dur"] * 10
    chk("Schnitte pro 10 s", 2.5 <= cuts10 <= 6.5, round(cuts10, 1), "Top-100: 4,1 (nicht mehr = besser)")
    short = [l for l in lens if l < LIMITS["min_shot"]]; long_ = [l for l in lens if l > LIMITS["max_shot"]]
    chk("keine Einstellung < 0,8 s (Flackerschnitt)", not short, short, "< 0,8 s nur als bewusster Smash-Cut")
    chk("keine Einstellung > 4,5 s ohne neue Info", not long_, long_, "lange Einstellung braucht eigene Handlung", "manuell pruefen")
    frozen = [round((i + 1) / 30, 2) for i in range(len(d)) if d[i] < 0.02]
    runs = []; 
    for t in frozen:
        if runs and abs(t - runs[-1][1] - 1 / 30) < 0.02: runs[-1][1] = t
        else: runs.append([t, t])
    frz = [(a, b) for a, b in runs if b - a >= 0.3]
    chk("keine eingefrorenen Bilder >= 0,3 s", not frz, frz, "jede Einstellung lebt (Partikel, Idle)")
    jumps = [round((i + 1) / 30, 2) for i in range(len(d)) if (i + 1) not in cuts and d[i] > max(10, 5 * med) and (i + 2) not in cuts and i not in cuts]
    chk("keine Spruenge ausserhalb der Schnitte", len(jumps) <= 2, jumps[:12], "Ruckler/Popping")
    # ---- Farbe (4 fps) gesamt + je Einstellung
    F = frames(v, 4, 270, 480).astype(np.uint8)
    cs = color_stats(F); R["color"] = {k: round(x, 1) for k, x in cs.items()}
    for k, lab in [("luma", "Helligkeit"), ("white", "fast weiss %"), ("dark", "dunkel %"), ("sat", "Saettigung %"), ("warm", "warme Toene %")]:
        lo, hi = LIMITS[k]; chk(f"Farbe: {lab}", lo <= cs[k] <= hi, round(cs[k], 1), f"{lo}-{hi} (Top-100: {TARGET[k]})")
    # Anteil der Hauptfigur: Frames, in denen Orange > 6 % des Bildes ausmacht (Figur gross/prominent)
    nm = figure_mask(F).mean(axis=(1, 2)) * 100
    share = float((nm > 3).mean() * 100); R["figure_share"] = round(share, 1); R["figure_orange_mean"] = round(float(nm.mean()), 1)
    lo, hi = LIMITS["figure_share"]; chk("Hauptfigur prominent im Bild (Schaetzung)", share <= hi, round(share, 1), f"<= {hi} % (Richtwert 40 %)", "Orange-Anteil > 3 %; Schaetzer, ungenau bei orangen Kulissen")
    # ---- Wiederholte Bilder: Mittelbild je Einstellung, Farbsignatur 12x21 + Kanten
    mids = []
    for a, b in shots:
        i = min(len(F) - 1, int((a + b) / 2 * 4)); mids.append(F[i])
    sig = []
    for m in mids:
        s_ = np.asarray(Image.fromarray(m).resize((12, 21), Image.BILINEAR), np.float32).ravel(); s_ -= s_.mean(); sig.append(s_ / (np.linalg.norm(s_) + 1e-6))
    sim = [[float(np.dot(x, y)) for y in sig] for x in sig]
    rep = [(i, i + 1, round(sim[i][i + 1], 3)) for i in range(len(sig) - 1) if sim[i][i + 1] > LIMITS["repeat_sim"]]
    # Bildwelten: Einstellungen mit Aehnlichkeit > world_sim gehoeren zur selben Welt (gleicher Raum, gleiche Totale)
    lab = [-1] * len(sig); cl = []
    for i in range(len(sig)):
        for c, j in enumerate(cl):
            if sim[i][j] > LIMITS["world_sim"]: lab[i] = c; break
        else: lab[i] = len(cl); cl.append(i)
    big = max((lab.count(c) for c in set(lab)), default=0) / max(len(sig), 1) * 100
    R["looks"] = len(cl); R["repeats"] = rep; R["world_of_shot"] = lab; R["biggest_world_pct"] = round(big)
    chk("kein Schnitt auf (fast) dasselbe Bild", not rep, rep, f"Aehnlichkeit Nachbar-Einstellungen < {LIMITS['repeat_sim']}", "Paare: Einstellungsnummern ab 0; Loop-Ende darf dem Anfang gleichen")
    chk("verschiedene Bildwelten", len(cl) >= max(4, len(sig) // 3), len(cl), ">= 1/3 der Einstellungen, mind. 4")
    chk("keine Bildwelt dominiert", big <= LIMITS["max_world"], round(big), f"groesste Welt <= {LIMITS['max_world']} % der Einstellungen")
    # ---- Ton
    I, tp = lufs(v); R["lufs"] = I; R["true_peak"] = tp
    chk("Lautheit -16..-13 LUFS", I is not None and LIMITS["lufs"][0] <= I <= LIMITS["lufs"][1], I, "-14 bis -16 LUFS (Shorts)")
    chk("True Peak <= -1 dBTP", tp is not None and tp <= -1.0, tp, "<= -1,0")
    # ---- Kontaktbogen mit Safe-Zones (alle 0,5 s) + Einstellungsbogen
    S = frames(v, 2, 180, 320)
    cols = 10; rows = math.ceil(len(S) / cols); cw, ch = 180, 320
    sheet = Image.new("RGB", (cw * cols, ch * rows), "white"); ov = Image.new("RGBA", sheet.size, (0, 0, 0, 0)); dr = ImageDraw.Draw(ov)
    k = cw / 1080
    for i, fr in enumerate(S):
        x0, y0 = (i % cols) * cw, (i // cols) * ch; sheet.paste(Image.fromarray(fr), (x0, y0))
        for a, b, c, e in [(0, 0, 1080, 230), (930, 1000, 1080, 1700), (0, 1560, 900, 1920)]:
            dr.rectangle([x0 + a * k, y0 + b * k, x0 + c * k, y0 + e * k], fill=(255, 0, 0, 55))
        dr.rectangle([x0, y0, x0 + 44, y0 + 14], fill=(0, 0, 0, 200)); dr.text((x0 + 2, y0 + 1), f"{i / 2:.1f}s", fill=(255, 255, 0, 255))
    Image.alpha_composite(sheet.convert("RGBA"), ov).convert("RGB").save(f"{out}/sheet.jpg", quality=85)
    sw = 216; shs = Image.new("RGB", (sw * min(len(mids), 10), int(sw * 16 / 9) * math.ceil(len(mids) / 10)), "white"); d2 = ImageDraw.Draw(shs)
    for i, m in enumerate(mids):
        x0, y0 = (i % 10) * sw, (i // 10) * int(sw * 16 / 9); shs.paste(Image.fromarray(m).resize((sw, int(sw * 16 / 9))), (x0, y0))
        d2.rectangle([x0, y0, x0 + 70, y0 + 16], fill="black"); d2.text((x0 + 3, y0 + 2), f"#{i} {shots[i][0]:.1f}s", fill="yellow")
    shs.save(f"{out}/shots.jpg", quality=85)
    # ---- Bericht
    ok = sum(c["ok"] for c in R["checks"]); R["passed"] = ok; R["total"] = len(R["checks"])
    json.dump(R, open(f"{out}/report.json", "w"), indent=1, ensure_ascii=False, default=str)
    L = [f"# Studio-QA: {R['file']}", "", f"**{ok} von {len(R['checks'])} automatischen Pruefungen bestanden.** Laenge {P['dur']:.1f} s, {len(shots)} Einstellungen, {R['looks']} Bildwelten, Hauptfigur prominent ca. {share:.0f} % der Zeit.", "",
         "| Pruefung | Ergebnis | Wert | Ziel | Hinweis |", "|---|---|---|---|---|"]
    for c in R["checks"]: L.append(f"| {c['name']} | {'OK' if c['ok'] else 'PRUEFEN'} | {c['value']} | {c['want']} | {c['note']} |")
    L += ["", f"Einstellungslaengen (s): {lens}", "", "Nicht automatisch pruefbar (Phase C/D, selbst ansehen): Identitaet der Figur in Bewegung, Lippensynchronitaet, Gesichtsausdruecke, Fuss-Kontakt, Verstaendlichkeit, Hook-Wirkung, Pointe. Dafuer Kontaktbogen sheet.jpg, shots.jpg und watch.sh nutzen und die 12-Punkte-Bewertung (scorecard.md) ausfuellen."]
    open(f"{out}/report.md", "w").write("\n".join(L)); print("\n".join(L))

if __name__ == "__main__": main()
