    // ---------------------------------------------------------------- workout editor: values (no page access)
    // The numbers behind the editor's widgets: target kinds and how they convert into each other, what the watch
    // will get in words, and time / distance text. Pure functions of the session's form data `f` (athlete
    // thresholds, labels, zones) and Garmin's own zones, so tests can run this file on its own.
    function makeEditorValues(f, garminZones) {
      // ---- target: pick HOW to set it (pace, % of threshold, zone, heart rate, power...), then its value.
      // The line under it always shows what the watch will get. Switching keeps the effort where it can.
      const A = f.athlete || {}, LBL = f.target_labels || {}, NEEDS = f.target_needs || {};
      const PZ = f.pace_zones || {};
      const HRZ = { 1: "Warm-up", 2: "Easy", 3: "Aerobic", 4: "Threshold", 5: "Maximum" };
      const PWZ = { 1: "Recovery", 2: "Endurance", 3: "Tempo", 4: "Threshold", 5: "VO2 max", 6: "Anaerobic", 7: "Sprint" };
      const THR_NAME = { threshold_pace_s: "threshold pace", threshold_hr: "threshold heart rate", ftp_w: "FTP" };
      const mmss = (s) => { s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
      const paceS = (t) => { const m = String(t).trim().match(/^(\d{1,2}):([0-5]\d)$/); return m ? +m[1] * 60 + +m[2] : null; };
      const range = (v) => { const p = String(v ?? "").split("-").map(x => x.trim()); return [p[0] || "", p[1] || ""]; };
      // [unit, placeholder lo, placeholder hi, what "lo/hi" mean]
      const RANGES = { pace: ["/km", "4:00", "4:10", "fastest", "slowest"], pace_pct_threshold: ["%", "100", "105", "min", "max"],
        hr: ["bpm", "140", "155", "min", "max"], hr_pct_threshold: ["%", "85", "90", "min", "max"],
        power: ["W", "200", "220", "min", "max"], power_pct_ftp: ["%", "88", "94", "min", "max"] };
      const ZONES = { pace_zone: PZ, hr_zone: HRZ, power_zone: PWZ };
      // Garmin's own heart-rate and power zones (what the watch uses for zone targets), read from Garmin Connect
      let GZ = garminZones || {};
      function zoneRange(kind, z) {
        if (kind === "pace_zone") return A.threshold_pace_s && PZ[z] ? `${mmss(A.threshold_pace_s / (PZ[z].hi / 100))}–${mmss(A.threshold_pace_s / (PZ[z].lo / 100))} /km` : "";
        const r = (kind === "hr_zone" ? GZ.hr_zones : GZ.power_zones || [])?.[z - 1];
        if (!r) return "";
        return kind === "hr_zone" ? `${r[0]}–${r[1]} bpm` : r[1] == null ? `${r[0]}+ W` : `${r[0]}–${r[1]} W`;
      }
      const zoneLabel = (kind, z) => { const n = ZONES[kind][z], name = typeof n === "string" ? n : n.name, r = zoneRange(kind, z);
        return `Z${z} ${name}${r ? ` · ${r}` : ""}`; };
      const DEFAULTS = {  // a sensible starting value per step kind when the effort can't be carried over
        pace_pct_threshold: { warmup: "75-82", interval: "100-105", recovery: "70-78", cooldown: "72-80", rest: "70-78" },
        hr_pct_threshold: { warmup: "75-85", interval: "95-100", recovery: "65-75", cooldown: "70-80", rest: "65-75" },
        power_pct_ftp: { warmup: "50-65", interval: "95-105", recovery: "40-55", cooldown: "45-60", rest: "40-55" },
        zone: { warmup: 2, interval: 4, recovery: 1, cooldown: 1, rest: 1 } };

      // the effort as numbers in its own family: pace {fast, slow} s/km, hr {lo, hi} bpm, power {lo, hi} W
      function effort(kind, v) {
        const [a, b] = range(v), n = (x) => parseFloat(x);
        if (kind === "pace") { const p = [paceS(a), paceS(b)].filter(x => x); return p.length ? { fam: "pace", fast: Math.min(...p), slow: Math.max(...p) } : null; }
        if (kind === "pace_pct_threshold" && A.threshold_pace_s && n(a)) { const lo = n(a), hi = n(b) || lo; return { fam: "pace", fast: A.threshold_pace_s / (Math.max(lo, hi) / 100), slow: A.threshold_pace_s / (Math.min(lo, hi) / 100) }; }
        if (kind === "pace_zone" && A.threshold_pace_s && PZ[v]) return { fam: "pace", fast: A.threshold_pace_s / (PZ[v].hi / 100), slow: A.threshold_pace_s / (PZ[v].lo / 100) };
        if (kind === "hr" && n(a)) return { fam: "hr", lo: n(a), hi: n(b) || n(a) };
        if (kind === "hr_pct_threshold" && A.threshold_hr && n(a)) return { fam: "hr", lo: A.threshold_hr * n(a) / 100, hi: A.threshold_hr * (n(b) || n(a)) / 100 };
        if (kind === "power" && n(a)) return { fam: "power", lo: n(a), hi: n(b) || n(a) };
        if (kind === "power_pct_ftp" && A.ftp_w && n(a)) return { fam: "power", lo: A.ftp_w * n(a) / 100, hi: A.ftp_w * (n(b) || n(a)) / 100 };
        return null;
      }
      const FAMILY = { pace: "pace", pace_pct_threshold: "pace", pace_zone: "pace", hr: "hr", hr_pct_threshold: "hr", power: "power", power_pct_ftp: "power" };
      // a value for `kind` with the same effort, else a default for this kind of step
      function convert(fromKind, fromVal, kind, stepKind) {
        const e = effort(fromKind, fromVal), r = (x) => Math.round(x);
        if (e && FAMILY[kind] === e.fam && !missing(kind)) {
          if (kind === "pace") return `${mmss(e.fast)}-${mmss(e.slow)}`;
          // percentages round outward, so the converted range always covers the original one
          if (kind === "pace_pct_threshold") return `${Math.floor(A.threshold_pace_s / e.slow * 100)}-${Math.ceil(A.threshold_pace_s / e.fast * 100)}`;
          if (kind === "pace_zone") { const mid = A.threshold_pace_s / ((e.fast + e.slow) / 2) * 100; return +(Object.keys(PZ).find(z => mid >= PZ[z].lo && mid < PZ[z].hi) || (mid >= 101 ? 5 : 1)); }
          if (kind === "hr") return `${r(e.lo)}-${r(e.hi)}`;
          if (kind === "hr_pct_threshold") return `${Math.floor(e.lo / A.threshold_hr * 100)}-${Math.ceil(e.hi / A.threshold_hr * 100)}`;
          if (kind === "power") return `${r(e.lo)}-${r(e.hi)}`;
          if (kind === "power_pct_ftp") return `${Math.floor(e.lo / A.ftp_w * 100)}-${Math.ceil(e.hi / A.ftp_w * 100)}`;
        }
        const sk = stepKind in DEFAULTS.zone ? stepKind : "interval";
        if (ZONES[kind]) return DEFAULTS.zone[sk];
        if (DEFAULTS[kind]) return DEFAULTS[kind][sk];
        // absolute kinds: from the default % when the threshold is known
        if (kind === "pace" && A.threshold_pace_s) return convert("pace_pct_threshold", DEFAULTS.pace_pct_threshold[sk], kind, sk);
        if (kind === "hr" && A.threshold_hr) return convert("hr_pct_threshold", DEFAULTS.hr_pct_threshold[sk], kind, sk);
        if (kind === "power" && A.ftp_w) return convert("power_pct_ftp", DEFAULTS.power_pct_ftp[sk], kind, sk);
        if (kind === "swim_intensity") return (f.swim_intensities || ["moderate"])[0];
        if (kind === "css_offset") return 0;
        return "";
      }
      // what the watch gets, in words
      function equiv(kind, v) {
        const e = effort(kind, v);
        if (kind === "pace" && e) return A.threshold_pace_s ? `${Math.round(A.threshold_pace_s / e.slow * 100)}–${Math.round(A.threshold_pace_s / e.fast * 100)}% of your threshold pace (${mmss(A.threshold_pace_s)} /km)` : "";
        if ((kind === "pace_pct_threshold" || kind === "pace_zone") && e) return `Your watch gets ${mmss(e.fast)}–${mmss(e.slow)} /km (threshold ${mmss(A.threshold_pace_s)} /km)`;
        if (kind === "hr" && e) return A.threshold_hr ? `${Math.round(e.lo / A.threshold_hr * 100)}–${Math.round(e.hi / A.threshold_hr * 100)}% of your threshold heart rate (${A.threshold_hr} bpm)` : "";
        if (kind === "hr_pct_threshold" && e) return `Your watch gets ${Math.round(e.lo)}–${Math.round(e.hi)} bpm (threshold ${A.threshold_hr} bpm)`;
        if (kind === "power" && e) return A.ftp_w ? `${Math.round(e.lo / A.ftp_w * 100)}–${Math.round(e.hi / A.ftp_w * 100)}% of FTP (${A.ftp_w} W)` : "";
        if (kind === "power_pct_ftp" && e) return `Your watch gets ${Math.round(e.lo)}–${Math.round(e.hi)} W (FTP ${A.ftp_w} W)`;
        if (kind === "hr_zone" || kind === "power_zone") {
          const r = zoneRange(kind, v), what = kind === "hr_zone" ? "heart-rate" : "power";
          return r ? `Your watch uses your Garmin ${what} zone ${v}: ${r}` : `Uses the ${what} zones set in Garmin Connect`;
        }
        if (kind === "css_offset") return "Seconds per 100 m faster (−) or slower (+) than the CSS set in Garmin Connect";
        return "";
      }
      // the threshold a kind needs when it isn't set (e.g. "ftp_w"), else null
      const missing = (kind) => NEEDS[kind] && !A[NEEDS[kind]] ? NEEDS[kind] : null;

      // Time / distance: a number and a unit. A step's end offers min, sec, km and m (switching between time and
      // distance swaps duration: for distance: in the file); exercise time and rest offer min and sec.
      const toSec = (v) => {
        const t = String(v).trim().toLowerCase().replace(/\s/g, "");
        let m = t.match(/^(\d+):(\d{2})$/); if (m) return +m[1] * 60 + +m[2];
        m = t.match(/^(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)(?:min|m))?(?:(\d+)s)?$/);
        if (m && m.slice(1).some(Boolean)) return Math.round((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0));
        return /^\d+$/.test(t) ? +t : null;
      };
      const toMeters = (v) => {
        const t = String(v).trim().toLowerCase().replace(/\s/g, "");
        let m = t.match(/^(\d+(?:\.\d+)?)km$/); if (m) return +m[1] * 1000;
        m = t.match(/^(\d+(?:\.\d+)?)m?$/); return m ? +m[1] : null;
      };
      const fmtEnd = (n, unit) => {
        if (n === "" || n == null || isNaN(n)) return "";
        n = Number(n);
        if (unit === "min") return Number.isInteger(n) ? `${n}min` : `${Math.round(n * 60)}s`;
        if (unit === "s") return `${Math.round(n)}s`;
        if (unit === "km") return `${+n.toFixed(3)}km`;
        return `${Math.round(n)}m`;
      };

      return {
        LBL, THR_NAME, RANGES, ZONES, range, zoneLabel, effort, convert, equiv, missing, toSec, toMeters, fmtEnd,
        hasGarminZones: () => !!(GZ.hr_zones || GZ.power_zones),
        setGarminZones: (g) => { GZ = g || {}; },
      };
    }

