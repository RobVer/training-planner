  // ---------------------------------------------------------------- preferences (per viewer)
  function guessPrefs() {
    const imperial = /^en-(US|LR)\b|^my\b/i.test(LOC);
    let week = 1;
    try { const wi = new Intl.Locale(LOC).weekInfo || new Intl.Locale(LOC).getWeekInfo?.(); if (wi && wi.firstDay === 7) week = 0; } catch {}
    return { units: imperial ? "imperial" : "metric", week, text: "normal" };
  }
  const prefs = (() => {
    const base = guessPrefs();
    try { return Object.assign(base, JSON.parse(localStorage.getItem("gp-prefs") || "{}")); } catch { return base; }
  })();
  function savePrefs() { try { localStorage.setItem("gp-prefs", JSON.stringify(prefs)); } catch {} }

  // ---------------------------------------------------------------- dates
  const parse = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
  const iso = (dt) => dt.toISOString().slice(0, 10);
  const addDays = (dt, n) => new Date(dt.getTime() + n * 86400000);
  const fmtDate = (dt, o) => dt.toLocaleDateString(LOC, { timeZone: "UTC", ...o });
  const shortDay = (dt) => fmtDate(dt, { weekday: "short" });
  const dayMonth = (dt) => fmtDate(dt, { day: "numeric", month: "short" });
  const longDate = (dt) => fmtDate(dt, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  function todayIn(tz) {
    // no timezone in the plan: this computer's own date
    try { return new Intl.DateTimeFormat("en-CA", { timeZone: tz || undefined, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); }
    catch { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }  // local date
  }

  // ---------------------------------------------------------------- units
  const MILE = 1609.344;
  const clock = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
  const dur = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
    return h ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`; };
  const trim = (x, d) => x.toFixed(d).replace(/\.?0+$/, "");
  function dist(m, sport, isTotal) {  // track and pool distances stay in metres; longer ones follow the unit setting
    if (sport === "swimming") return isTotal && m >= 1000 ? `${trim(m / 1000, 1)} km` : `${Math.round(m)} m`;
    if (m < (prefs.units === "imperial" ? 1600 : 1000)) return `${Math.round(m)} m`;
    return prefs.units === "imperial" ? `${trim(m / MILE, 2)} mi` : `${trim(m / 1000, 1)} km`;
  }
  function pace(lowMps, highMps) {
    const unit = prefs.units === "imperial" ? MILE : 1000;
    return `${clock(unit / highMps)}–${clock(unit / lowMps)} per ${prefs.units === "imperial" ? "mile" : "km"}`;
  }
  const kg = (x) => prefs.units === "imperial" ? `${Math.round(x * 2.20462)} lb` : `${trim(x, 1)} kg`;

