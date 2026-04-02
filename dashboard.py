"""
Stock Scanner Web Dashboard
Flask-based UI — auto-refreshes on a configurable interval (default 15 min).

Access: http://localhost:5000

Architecture:
  - Background thread runs the scanner on schedule
  - /api/state  returns JSON state (polled every 5 s by the browser)
  - /api/scan   POST triggers an immediate scan
  - /           serves the single-page dashboard HTML
"""

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta

from flask import Flask, Response, jsonify

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scanner import analyze_stock, load_config
from notifier import send_desktop_notification, send_telegram_message

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = Flask(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("dashboard.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared state (protected by _lock)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_state: dict = {
    "results":        [],
    "total_scanned":  0,
    "last_scan":      None,
    "next_scan_ts":   None,   # Unix timestamp (seconds) for countdown
    "scanning":       False,
    "progress":       0,
    "progress_total": 0,
    "current_symbol": "",
    "interval":       15,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _market(symbol: str) -> str:
    if symbol.endswith(".NS"):
        return "NSE"
    if symbol.endswith(".BO"):
        return "BSE"
    return "US"


def _safe(val, default=None):
    """Convert numpy/pandas scalar or NaN to a JSON-safe Python float."""
    if val is None:
        return default
    try:
        f = float(val)
        return default if f != f else round(f, 4)   # NaN → default
    except (TypeError, ValueError):
        return default


def _clean(r: dict) -> dict:
    """Produce a JSON-serialisable result dict from analyze_stock output."""
    return {
        "symbol":       r["symbol"],
        "market":       _market(r["symbol"]),
        "score":        int(r["score"]),
        "grade":        r.get("grade", "WATCH"),
        "price":        _safe(r.get("price"), 0),
        "change_pct":   _safe(r.get("change_pct"), 0),
        "rsi":          _safe(r.get("rsi")),
        "stoch_k":      _safe(r.get("stoch_k")),
        "volume_ratio": _safe(r.get("volume_ratio")),
        "ma_short":     _safe(r.get("ma_short")),
        "ma_long":      _safe(r.get("ma_long")),
        "bb_lower":     _safe(r.get("bb_lower")),
        "atr":          _safe(r.get("atr")),
        "stop_loss":    _safe(r.get("stop_loss")),
        "target":       _safe(r.get("target")),
        "signals":      r.get("signals", []),
    }

# ---------------------------------------------------------------------------
# Scanner logic
# ---------------------------------------------------------------------------

def _run_scan(config: dict, notify: bool = True) -> None:
    symbols   = config.get("stocks", [])
    min_score = config.get("min_signal_score", 5)
    interval  = config.get("scan_interval_minutes", 15)

    with _lock:
        _state.update(
            scanning=True, progress=0,
            progress_total=len(symbols), results=[], interval=interval,
        )

    hits = []
    for i, sym in enumerate(symbols, 1):
        with _lock:
            _state["progress"] = i
            _state["current_symbol"] = sym
        r = analyze_stock(sym, config)
        if r and r["score"] >= min_score:
            hits.append(_clean(r))
        time.sleep(0.4)

    hits.sort(key=lambda x: x["score"], reverse=True)
    now = datetime.now()

    with _lock:
        _state.update(
            results        = hits,
            total_scanned  = len(symbols),
            last_scan      = now.strftime("%d %b %Y  %H:%M:%S"),
            next_scan_ts   = (now + timedelta(minutes=interval)).timestamp(),
            scanning       = False,
            current_symbol = "",
        )

    log.info(f"Scan done — {len(hits)} signal(s) from {len(symbols)} stocks.")

    if config.get("save_results", True):
        _save(hits, config)

    if notify:
        _notify(hits, len(symbols), config)


def _save(results: list, config: dict) -> None:
    folder = config.get("results_folder", "results")
    if not results:
        return
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    try:
        import pandas as pd
        pd.DataFrame([{
            "Symbol":    r["symbol"],
            "Market":    r["market"],
            "Score":     r["score"],
            "Price":     r.get("price") or 0,
            "Change%":   r.get("change_pct") or 0,
            "RSI":       r.get("rsi") or 0,
            "Stoch_K":   r.get("stoch_k") or 0,
            "Vol_Ratio": r.get("volume_ratio") or 0,
            "Signals":   " | ".join(r.get("signals", [])),
        } for r in results]).to_csv(
            os.path.join(folder, f"signals_{stamp}.csv"), index=False
        )
        log.info(f"CSV saved → {folder}/signals_{stamp}.csv")
    except Exception as e:
        log.warning(f"Could not save CSV: {e}")


def _format_telegram(results: list, total: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    if not results:
        return (
            f"📊 *Stock Scanner — {now}*\n\n"
            f"No buy signals today.\nScanned {total} stocks."
        )
    lines = [f"📈 *STOCK SCANNER — {now}*", f"🎯 *{len(results)} Buy Signal(s)*\n"]
    for i, r in enumerate(results[:10], 1):
        curr = "₹" if r["market"] in ("NSE", "BSE") else "$"
        chg_val = r.get("change_pct") or 0
        chg = f"+{chg_val:.2f}%" if chg_val >= 0 else f"{chg_val:.2f}%"
        icon = "🔥" if r["score"] >= 10 else "🚀" if r["score"] >= 7 else "📊"
        lines.append(f"{icon} *{i}. {r['symbol']}* | Score: {r['score']} | {curr}{r.get('price', 0):.2f} ({chg})")
        rsi = f"{r['rsi']:.1f}" if r.get("rsi") is not None else "—"
        vol = f"{r['volume_ratio']:.1f}x" if r.get("volume_ratio") is not None else "—"
        lines.append(f"   RSI: {rsi} | Vol: {vol}")
        for sig in r.get("signals", [])[:3]:
            lines.append(f"   • {sig}")
        lines.append("")
    lines.append(f"_Scanned {total} stocks total._")
    return "\n".join(lines)


def _notify(results: list, total: int, config: dict) -> None:
    if config.get("desktop_notification", True):
        if results:
            top = ", ".join(r["symbol"] for r in results[:5])
            send_desktop_notification(
                f"Stock Scanner — {len(results)} Signal(s)!",
                f"Top picks: {top}",
            )
        else:
            send_desktop_notification(
                "Stock Scanner — Scan Complete",
                f"Scanned {total} stocks. No strong buy signals.",
            )
    tg = config.get("telegram", {})
    if tg.get("enabled") and tg.get("bot_token") not in (None, "YOUR_BOT_TOKEN_HERE"):
        send_telegram_message(tg["bot_token"], tg["chat_id"],
                              _format_telegram(results, total))


def _scheduler(config: dict) -> None:
    interval = config.get("scan_interval_minutes", 15)
    log.info(f"Scheduler: scan every {interval} min — first scan starting now")
    _run_scan(config, notify=True)
    while True:
        time.sleep(interval * 60)
        _run_scan(load_config(), notify=True)   # re-read config each cycle

# ---------------------------------------------------------------------------
# Flask routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    config = load_config()
    cfg_json = json.dumps({
        "interval": config.get("scan_interval_minutes", 15),
        "total":    len(config.get("stocks", [])),
    })
    return Response(_HTML.replace("__CFG__", cfg_json), mimetype="text/html")


@app.route("/api/state")
def api_state():
    with _lock:
        return jsonify(dict(_state))


@app.route("/api/scan", methods=["POST"])
def api_scan():
    with _lock:
        if _state["scanning"]:
            return jsonify({"ok": False, "msg": "Already scanning — please wait."})
    config = load_config()
    threading.Thread(target=_run_scan, args=(config, True), daemon=True).start()
    return jsonify({"ok": True})

# ---------------------------------------------------------------------------
# Dashboard HTML (single-page, Bootstrap 5 dark, vanilla JS polling)
# ---------------------------------------------------------------------------

_HTML = r"""<!doctype html>
<html lang="en" data-bs-theme="dark" id="root">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stock Scanner Dashboard</title>
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css" rel="stylesheet">
<style>
  /* ── Dark theme (default) ─────────────────────────────────────────── */
  [data-bs-theme=dark] body{background:#0d1117;color:#c9d1d9}
  [data-bs-theme=dark] .navbar{background:#161b22!important;border-bottom:1px solid #30363d}
  [data-bs-theme=dark] .stat-card{background:#161b22;border:1px solid #30363d}
  [data-bs-theme=dark] .signal-card{background:#161b22;border-color:#30363d}
  [data-bs-theme=dark] .card-hdr{background:#1c2128;border-bottom-color:#30363d}
  [data-bs-theme=dark] .card-ftr{background:#1c2128;border-top-color:#30363d;color:#8b949e}
  [data-bs-theme=dark] .ind-box{background:#0d1117}
  [data-bs-theme=dark] .prog-wrap{background:#161b22;border-color:#30363d}
  [data-bs-theme=dark] .prog-track{background:#21262d}
  [data-bs-theme=dark] .sig-item{color:#c9d1d9}
  [data-bs-theme=dark] .empty-state{color:#8b949e}
  [data-bs-theme=dark] .stat-lbl,[data-bs-theme=dark] .ind-lbl{color:#8b949e}
  [data-bs-theme=dark] ::-webkit-scrollbar-thumb{background:#30363d}

  /* ── Light theme ─────────────────────────────────────────────────────── */
  [data-bs-theme=light] body{background:#f0f2f5;color:#1a1a2e}
  [data-bs-theme=light] .navbar{background:#ffffff!important;border-bottom:1px solid #d0d7de}
  [data-bs-theme=light] .stat-card{background:#ffffff;border:1px solid #d0d7de}
  [data-bs-theme=light] .signal-card{background:#ffffff;border-color:#d0d7de;box-shadow:0 1px 4px rgba(0,0,0,.08)}
  [data-bs-theme=light] .signal-card:hover{box-shadow:0 6px 20px rgba(0,0,0,.12)}
  [data-bs-theme=light] .card-hdr{background:#f6f8fa;border-bottom-color:#d0d7de}
  [data-bs-theme=light] .card-ftr{background:#f6f8fa;border-top-color:#d0d7de;color:#57606a}
  [data-bs-theme=light] .ind-box{background:#f0f2f5}
  [data-bs-theme=light] .prog-wrap{background:#ffffff;border-color:#d0d7de}
  [data-bs-theme=light] .prog-track{background:#e1e4e8}
  [data-bs-theme=light] .sig-item{color:#24292f}
  [data-bs-theme=light] .empty-state{color:#57606a}
  [data-bs-theme=light] .stat-lbl,[data-bs-theme=light] .ind-lbl{color:#57606a}
  [data-bs-theme=light] ::-webkit-scrollbar-thumb{background:#d0d7de}

  /* ── Shared ──────────────────────────────────────────────────────────── */
  body{font-family:'Segoe UI',system-ui,sans-serif;transition:background .25s,color .25s}
  .stat-card{border-radius:12px;padding:1.2rem;text-align:center;height:100%;transition:background .25s}
  .stat-val{font-size:2rem;font-weight:700;line-height:1.1}
  .stat-lbl{font-size:.7rem;margin-top:.3rem;text-transform:uppercase;letter-spacing:.06em}
  .signal-card{border-radius:12px;border:1px solid;height:100%;transition:transform .15s,box-shadow .15s,background .25s}
  .card-hdr{border-radius:12px 12px 0 0;padding:.6rem 1rem}
  .card-ftr{border-radius:0 0 12px 12px;padding:.35rem 1rem;font-size:.68rem}
  .ind-box{border-radius:8px;padding:.5rem .3rem;text-align:center;transition:background .25s}
  .ind-lbl{font-size:.62rem;text-transform:uppercase;letter-spacing:.05em}
  .ind-val{font-size:1.05rem;font-weight:700;line-height:1.25}
  .filter-btn{border-radius:20px;padding:.25rem .9rem;font-size:.8rem;font-weight:500}
  .prog-wrap{border-radius:10px;padding:.75rem 1rem;transition:background .25s}
  .prog-track{border-radius:3px;height:5px;overflow:hidden}
  .prog-fill{height:100%;border-radius:3px;background:linear-gradient(90deg,#238636,#3fb950);transition:width .5s ease}
  .mkt-badge{font-size:.6rem;padding:.2em .5em;border-radius:4px;vertical-align:middle;font-weight:600;letter-spacing:.03em}
  .stars{letter-spacing:1px}
  .score-pill{font-size:.8rem;padding:.3em .7em;border-radius:20px;font-weight:700}
  .sig-item{font-size:.78rem;padding:.1rem 0}
  .empty-state{padding:4rem 1rem;text-align:center}
  .empty-icon{font-size:3.5rem}
  .pulse{animation:pulse 1.2s ease-in-out infinite}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
  @keyframes spin{from{transform:rotate(0deg)}to{transform:rotate(360deg)}}
  .spin-icon{animation:spin 1s linear infinite;display:inline-block}
  .theme-toggle{width:2.1rem;height:2.1rem;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:1rem;transition:background .2s,transform .2s}
  .theme-toggle:hover{transform:rotate(20deg)}
  ::-webkit-scrollbar{width:5px}
</style>
</head>
<body>

<!-- Navbar -->
<nav class="navbar navbar-expand-lg sticky-top px-4 py-2">
  <span class="navbar-brand fw-bold fs-5 mb-0">
    <i class="bi bi-graph-up-arrow text-success me-2"></i>Stock Scanner
  </span>
  <div class="ms-auto d-flex align-items-center gap-3">
    <span class="text-muted small d-none d-md-inline" id="nav-lbl"></span>
    <button class="btn btn-sm btn-outline-secondary theme-toggle" id="btn-theme"
            onclick="toggleTheme()" title="Switch light / dark mode">
      <i class="bi bi-moon-stars-fill" id="theme-icon"></i>
    </button>
    <button class="btn btn-sm btn-outline-success px-3" id="btn-scan" onclick="scanNow()">
      <i class="bi bi-play-fill me-1"></i>Scan Now
    </button>
  </div>
</nav>

<div class="container-fluid px-3 px-md-4 py-4" style="max-width:1600px">

  <!-- Stat cards -->
  <div class="row g-3 mb-4">
    <div class="col-6 col-md-3">
      <div class="stat-card">
        <div class="stat-val text-info" id="s-scanned">—</div>
        <div class="stat-lbl">Stocks Scanned</div>
      </div>
    </div>
    <div class="col-6 col-md-3">
      <div class="stat-card">
        <div class="stat-val text-success" id="s-signals">—</div>
        <div class="stat-lbl">Buy Signals</div>
      </div>
    </div>
    <div class="col-6 col-md-3">
      <div class="stat-card">
        <div class="stat-val text-warning" style="font-size:1rem;line-height:1.8" id="s-last">—</div>
        <div class="stat-lbl">Last Scan</div>
      </div>
    </div>
    <div class="col-6 col-md-3">
      <div class="stat-card">
        <div class="stat-val text-primary" id="s-countdown">—</div>
        <div class="stat-lbl" id="s-countdown-lbl">Next Scan In</div>
      </div>
    </div>
  </div>

  <!-- Progress -->
  <div class="prog-wrap mb-3" id="prog-wrap" style="display:none">
    <div class="d-flex justify-content-between align-items-center mb-2">
      <div class="small">
        <i class="bi bi-arrow-repeat text-info me-1 spin-icon"></i>
        Scanning <strong class="text-info" id="prog-sym">...</strong>
      </div>
      <div class="small text-muted">
        <span id="prog-n">0</span> / <span id="prog-t">0</span>
      </div>
    </div>
    <div class="prog-track">
      <div class="prog-fill" id="prog-fill" style="width:0%"></div>
    </div>
  </div>

  <!-- Filter bar -->
  <div class="d-flex align-items-center justify-content-between flex-wrap gap-2 mb-3">
    <div class="d-flex gap-2 flex-wrap" id="filter-bar">
      <button class="btn btn-sm filter-btn btn-success active" data-f="ALL" onclick="setFilter('ALL')">
        <i class="bi bi-grid-fill me-1"></i>All
      </button>
      <button class="btn btn-sm filter-btn btn-outline-secondary" data-f="US" onclick="setFilter('US')">
        <i class="bi bi-flag-fill me-1"></i>US (NYSE/NASDAQ)
      </button>
      <button class="btn btn-sm filter-btn btn-outline-primary" data-f="NSE" onclick="setFilter('NSE')">
        <i class="bi bi-currency-rupee me-1"></i>NSE India
      </button>
      <button class="btn btn-sm filter-btn btn-outline-warning" data-f="BSE" onclick="setFilter('BSE')">
        <i class="bi bi-currency-rupee me-1"></i>BSE India
      </button>
    </div>
    <div class="small text-muted" id="result-count"></div>
  </div>

  <!-- Results grid -->
  <div class="row g-3" id="grid">
    <div class="col-12 empty-state">
      <div class="empty-icon">⏳</div>
      <div class="fs-5 mt-2 fw-semibold">Starting first scan…</div>
      <div class="small mt-1">Sit back, results will appear shortly</div>
    </div>
  </div>

</div>

<!-- Footer -->
<div class="text-center text-muted py-3 small" style="border-top:1px solid #30363d;margin-top:3rem">
  Stock Scanner Dashboard &nbsp;·&nbsp; Data via Yahoo Finance &nbsp;·&nbsp; Not financial advice
</div>

<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script>
const CFG = __CFG__;        // injected by Flask at page load
let _st   = {};
let _flt  = 'ALL';

// ── Polling ───────────────────────────────────────────────────────────────────
async function poll() {
  try {
    _st = await fetch('/api/state').then(r => r.json());
    render();
  } catch(e) { console.warn('poll error', e); }
}
setInterval(poll, 5000);
setInterval(tick, 1000);
poll();

// ── Countdown ─────────────────────────────────────────────────────────────────
function tick() {
  const cd = document.getElementById('s-countdown');
  const lbl = document.getElementById('s-countdown-lbl');
  if (_st.scanning) {
    cd.textContent = '⟳';
    cd.classList.add('pulse');
    lbl.textContent = 'Scanning…';
    return;
  }
  cd.classList.remove('pulse');
  lbl.textContent = 'Next Scan In';
  if (!_st.next_scan_ts) { cd.textContent = '—'; return; }
  const rem = Math.max(0, _st.next_scan_ts - Date.now()/1000);
  const m = Math.floor(rem / 60), s = Math.floor(rem % 60);
  cd.textContent = m + ':' + String(s).padStart(2,'0');
}

// ── Filter ────────────────────────────────────────────────────────────────────
const _btnCls = {
  ALL:'btn-success',US:'btn-secondary',NSE:'btn-primary',BSE:'btn-warning',
};
const _outCls = {
  ALL:'btn-outline-success',US:'btn-outline-secondary',
  NSE:'btn-outline-primary',BSE:'btn-outline-warning',
};
function setFilter(f) {
  _flt = f;
  document.querySelectorAll('.filter-btn').forEach(b => {
    const k = b.dataset.f;
    b.className = 'btn btn-sm filter-btn ' + (k===f ? _btnCls[k] : _outCls[k]);
    if (k===f) b.classList.add('active');
  });
  renderGrid();
}

// ── Render ────────────────────────────────────────────────────────────────────
function render() {
  document.getElementById('s-scanned').textContent   = _st.total_scanned || '—';
  document.getElementById('s-signals').textContent   = _st.results?.length ?? '—';
  document.getElementById('s-last').textContent      = _st.last_scan || 'Pending…';
  document.getElementById('nav-lbl').textContent     =
    'Auto-scan every ' + (_st.interval || CFG.interval) + ' min';

  // Scan button
  const btn = document.getElementById('btn-scan');
  btn.disabled = _st.scanning;
  btn.innerHTML = _st.scanning
    ? '<span class="spinner-border spinner-border-sm me-1"></span>Scanning…'
    : '<i class="bi bi-play-fill me-1"></i>Scan Now';

  // Progress bar
  const pw = document.getElementById('prog-wrap');
  if (_st.scanning) {
    pw.style.display = 'block';
    const tot = _st.progress_total || CFG.total || 1;
    const pct = (_st.progress / tot * 100).toFixed(1);
    document.getElementById('prog-fill').style.width = pct + '%';
    document.getElementById('prog-sym').textContent  = _st.current_symbol || '…';
    document.getElementById('prog-n').textContent    = _st.progress || 0;
    document.getElementById('prog-t').textContent    = tot;
  } else {
    pw.style.display = 'none';
  }

  renderGrid();
}

function renderGrid() {
  const data = (_st.results || []).filter(r => _flt==='ALL' || r.market===_flt);
  document.getElementById('result-count').textContent =
    data.length + ' signal' + (data.length!==1?'s':'') + ' shown';

  const grid = document.getElementById('grid');
  if (!_st.last_scan && !_st.scanning) {
    grid.innerHTML = emptyHTML('⏳','Starting first scan…','Results will appear automatically');
    return;
  }
  if (data.length === 0) {
    const sub = _flt!=='ALL' ? 'for ' + _flt : 'today';
    grid.innerHTML = emptyHTML('📊','No buy signals ' + sub,
      'Last scan: ' + (_st.last_scan||'—'));
    return;
  }
  grid.innerHTML = data.map((r,i) => card(r, i+1, data.length)).join('');
}

function emptyHTML(icon, title, sub) {
  return '<div class="col-12 empty-state"><div class="empty-icon">'+icon+'</div>'
       + '<div class="fs-5 mt-2 fw-semibold">'+title+'</div>'
       + '<div class="small mt-1">'+sub+'</div></div>';
}

// ── Signal card ───────────────────────────────────────────────────────────────
const _borderCol = {FIRE:'#ff6b35',STRONG:'#238636',GOOD:'#9e6a03',WATCH:'#1f6feb'};
const _bgCol     = {FIRE:'danger',STRONG:'success',GOOD:'warning',WATCH:'info'};
const _mktBadge  = {US:'secondary',NSE:'primary',BSE:'warning'};
const _gradeIcon = {FIRE:'🔥',STRONG:'🚀',GOOD:'📊',WATCH:'🔍'};

function scoreClass(s) {
  return s>=12 ? 'danger' : s>=9 ? 'success' : s>=7 ? 'warning' : 'info';
}
function stars(s) {
  return s>=12?'★★★★★': s>=9?'★★★★☆': s>=7?'★★★☆☆':'★★☆☆☆';
}
function curr(mkt) { return mkt==='NSE'||mkt==='BSE' ? '₹' : '$'; }
function fmt(v, dec, fallback) {
  return v==null ? fallback||'—' : Number(v).toFixed(dec);
}

function card(r, rank, total) {
  const grade   = r.grade || 'WATCH';
  const bc      = _borderCol[grade]  || '#1f6feb';
  const bg      = _bgCol[grade]      || 'info';
  const gIcon   = _gradeIcon[grade]  || '📊';
  const mktBg   = _mktBadge[r.market] || 'secondary';
  const sym     = r.symbol.replace(/\.(NS|BO)$/, '');
  const exch    = r.symbol.includes('.') ? '.' + r.symbol.split('.').pop() : '';
  const cp      = curr(r.market);
  const chgVal  = r.change_pct || 0;
  const chgPos  = chgVal >= 0;
  const chgStr  = (chgPos?'+':'') + fmt(chgVal,2);
  const rsiCls  = r.rsi!=null && r.rsi<30 ? 'text-danger' : r.rsi<40 ? 'text-warning' : '';
  const stoCls  = r.stoch_k!=null && r.stoch_k<20 ? 'text-danger' : '';
  const volCls  = r.volume_ratio!=null && r.volume_ratio>1.5 ? 'text-info' : '';
  const warnTxt = bg==='warning' ? ' text-dark' : '';

  const stopStr   = r.stop_loss != null ? cp + fmt(r.stop_loss, 2) : '—';
  const targetStr = r.target    != null ? cp + fmt(r.target,    2) : '—';
  const atrStr    = r.atr       != null ? cp + fmt(r.atr,       2) : '—';

  // Risk:Reward badge
  const rr = (r.stop_loss != null && r.target != null && r.price != null)
    ? ((r.target - r.price) / (r.price - r.stop_loss)).toFixed(1) + ':1'
    : '—';

  const sigs = (r.signals||[]).map(s => {
    const warn = s.startsWith('⚠');
    return '<li class="sig-item">'
      + '<i class="bi bi-' + (warn ? 'exclamation-triangle-fill text-warning' : 'check2-circle text-'+bg) + ' me-1"></i>'
      + s + '</li>';
  }).join('');

  return `
<div class="col-12 col-md-6 col-xl-4">
<div class="signal-card" style="border:2px solid ${bc}">
  <div class="card-hdr d-flex justify-content-between align-items-center">
    <div class="d-flex align-items-center gap-2">
      <span class="badge bg-${mktBg} mkt-badge">${r.market}</span>
      <strong class="fs-5">${sym}</strong>
      <span class="text-muted" style="font-size:.68rem">${exch}</span>
    </div>
    <div class="d-flex align-items-center gap-2">
      <span class="score-pill bg-${bg}${warnTxt}">${gIcon} ${grade}</span>
      <span class="score-pill bg-${bg}${warnTxt} stars">${stars(r.score)}</span>
      <span class="score-pill bg-${bg}${warnTxt} fw-bold">${r.score}pt</span>
    </div>
  </div>
  <div style="padding:.9rem 1rem">
    <div class="d-flex justify-content-between align-items-baseline mb-3">
      <div class="fs-2 fw-bold">${cp}${fmt(r.price,2)}</div>
      <div class="fs-5 fw-semibold ${chgPos?'text-success':'text-danger'}">${chgStr}%</div>
    </div>
    <!-- Indicators row -->
    <div class="row g-2 mb-3">
      <div class="col-3"><div class="ind-box">
        <div class="ind-lbl">RSI</div>
        <div class="ind-val ${rsiCls}">${fmt(r.rsi,1)}</div>
      </div></div>
      <div class="col-3"><div class="ind-box">
        <div class="ind-lbl">Stoch</div>
        <div class="ind-val ${stoCls}">${fmt(r.stoch_k,1)}</div>
      </div></div>
      <div class="col-3"><div class="ind-box">
        <div class="ind-lbl">Vol</div>
        <div class="ind-val ${volCls}">${fmt(r.volume_ratio,1)}x</div>
      </div></div>
      <div class="col-3"><div class="ind-box">
        <div class="ind-lbl">ATR</div>
        <div class="ind-val">${atrStr}</div>
      </div></div>
    </div>
    <!-- Risk levels row -->
    <div class="row g-2 mb-3">
      <div class="col-4"><div class="ind-box">
        <div class="ind-lbl">Stop Loss</div>
        <div class="ind-val text-danger" style="font-size:.85rem">${stopStr}</div>
      </div></div>
      <div class="col-4"><div class="ind-box">
        <div class="ind-lbl">Target</div>
        <div class="ind-val text-success" style="font-size:.85rem">${targetStr}</div>
      </div></div>
      <div class="col-4"><div class="ind-box">
        <div class="ind-lbl">R:R Ratio</div>
        <div class="ind-val text-info" style="font-size:.85rem">${rr}</div>
      </div></div>
    </div>
    <!-- Signals -->
    <ul class="list-unstyled mb-0">${sigs}</ul>
  </div>
  <div class="card-ftr">Rank #${rank} of ${total} &nbsp;·&nbsp; ${r.market} market &nbsp;·&nbsp; Stop: ${stopStr}</div>
</div>
</div>`;
}

// ── Theme toggle ─────────────────────────────────────────────────────────────
function _applyTheme(theme) {
  document.getElementById('root').setAttribute('data-bs-theme', theme);
  const icon = document.getElementById('theme-icon');
  icon.className = theme === 'dark' ? 'bi bi-moon-stars-fill' : 'bi bi-sun-fill';
  try { localStorage.setItem('scanner-theme', theme); } catch(e){}
}
function toggleTheme() {
  const cur = document.getElementById('root').getAttribute('data-bs-theme');
  _applyTheme(cur === 'dark' ? 'light' : 'dark');
}
// Restore preference on load
(function(){
  const saved = (function(){ try{ return localStorage.getItem('scanner-theme'); }catch(e){ return null; } })();
  _applyTheme(saved || (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
})();

// ── Manual scan ───────────────────────────────────────────────────────────────
async function scanNow() {
  const r = await fetch('/api/scan', {method:'POST'});
  const d = await r.json();
  if (d.ok) setTimeout(poll, 800);
  else { alert(d.msg || 'Could not start scan'); }
}
</script>
</body>
</html>"""

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    config = load_config()
    t = threading.Thread(target=_scheduler, args=(config,), daemon=True)
    t.start()

    interval = config.get("scan_interval_minutes", 15)
    total    = len(config.get("stocks", []))
    print("\n" + "=" * 55)
    print("  STOCK SCANNER DASHBOARD")
    print("=" * 55)
    print(f"  URL      :  http://localhost:5000")
    print(f"  Interval :  every {interval} minutes (recommended)")
    print(f"  Stocks   :  {total} configured (US + NSE + BSE)")
    print(f"  Press Ctrl+C to stop")
    print("=" * 55 + "\n")

    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)
