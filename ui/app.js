(() => {
  const mode = window.location.hash === "#minibar" ? "minibar" : "dashboard";

  const EYE_OPEN_SVG = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>`;
  const EYE_OFF_SVG = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`;
  const PAUSE_SVG = `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>`;
  const PLAY_SVG = `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>`;

  const LANG_META = [
    { code: "0", badge: "C", title: "C Programming", sub: "Standard track" },
    { code: "1", badge: "JV", title: "Java Programming", sub: "Standard track" },
    { code: "2", badge: "PY", title: "Python Programming", sub: "Standard track" },
    { code: "3", badge: "C++", title: "C++ Programming", sub: "Standard track" },
    { code: "4", badge: "SQL", title: "SQL", sub: "Queries track" },
    { code: "5", badge: "DS", title: "Data Structures in C", sub: "Data structures" },
  ];

  const LEVEL_META = [
    { code: "1", label: "Level 1" },
    { code: "2", label: "Level 2" },
    { code: "3", label: "Level 3" },
    { code: "4", label: "Level 4" },
    { code: "5", label: "Level 5" },
    { code: "6", label: "Level 6" },
  ];

  let selectedLevel = "1";
  let selectedLanguage = "1";
  let lastLogCount = 0;
  let lastOptionsKey = "";
  let apiReady = false;

  const fmtTime = (sec) => {
    const s = Math.max(0, sec | 0);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(rem)}` : `${pad(m)}:${pad(rem)}`;
  };

  const classifyDot = (text) => {
    const low = (text || "").toLowerCase();
    if (/error|fail|invalid|stopped|exited|interrupted/.test(low)) return "error";
    if (/paused|pick|select|wait|captcha|retrying|fix & run|skip/.test(low)) return "warn";
    return "active";
  };

  const waitForApi = (requiredMethod = "poll_state") =>
    new Promise((resolve) => {
      const check = () => {
        const api = window.pywebview && window.pywebview.api;
        if (api && typeof api[requiredMethod] === "function") {
          apiReady = true;
          resolve(api);
          return true;
        }
        return false;
      };
      if (check()) return;
      const timer = setInterval(() => {
        if (check()) clearInterval(timer);
      }, 40);
      window.addEventListener("pywebviewready", () => {
        if (check()) clearInterval(timer);
      });
    });

  // ==================== DASHBOARD INIT ====================
  const initDashboard = async () => {
    const dashView = document.getElementById("dashboard-view");
    const splash = document.getElementById("splash");
    dashView.classList.remove("hidden");
    splash.classList.remove("hidden");

    // Always dismiss GK-Builds splash smoothly even if WebView2 bridge is still warming up
    setTimeout(() => {
      splash.classList.add("fade-out");
      setTimeout(() => splash.classList.add("hidden"), 360);
    }, 900);

    // Render level selector above language grid
    const levelGrid = document.getElementById("level-grid");
    levelGrid.innerHTML = "";
    LEVEL_META.forEach((lvl) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "level-pill";
      btn.dataset.code = lvl.code;
      btn.textContent = lvl.label;
      btn.addEventListener("click", () => {
        selectedLevel = lvl.code;
        refreshLevelUI();
      });
      levelGrid.appendChild(btn);
    });

    const refreshLevelUI = () => {
      document.querySelectorAll(".level-pill").forEach((el) => {
        el.classList.toggle("selected", el.dataset.code === selectedLevel);
      });
    };
    refreshLevelUI();

    // Render language grid immediately
    const grid = document.getElementById("language-grid");
    grid.innerHTML = "";
    LANG_META.forEach((lang) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "lang-tile";
      btn.dataset.code = lang.code;
      btn.innerHTML = `
        <span class="lang-badge">${lang.badge}</span>
        <span class="lang-text">
          <span class="lang-title">${lang.title}</span>
          <span class="lang-sub">${lang.sub}</span>
        </span>
      `;
      btn.addEventListener("click", () => {
        selectedLanguage = lang.code;
        refreshLangUI();
      });
      grid.appendChild(btn);
    });

    const manualBtn = document.getElementById("btn-manual-lang");
    manualBtn.addEventListener("click", () => {
      selectedLanguage = "manual";
      refreshLangUI();
    });

    const refreshLangUI = () => {
      document.querySelectorAll(".lang-tile").forEach((el) => {
        el.classList.toggle("selected", el.dataset.code === selectedLanguage);
      });
      manualBtn.classList.toggle("active", selectedLanguage === "manual");
    };
    refreshLangUI();

    // Eye toggles
    document.querySelectorAll(".eye-btn").forEach((btn) => {
      btn.innerHTML = EYE_OPEN_SVG;
      btn.addEventListener("click", () => {
        const target = document.getElementById(btn.dataset.toggle);
        const show = target.type === "password";
        target.type = show ? "text" : "password";
        btn.innerHTML = show ? EYE_OFF_SVG : EYE_OPEN_SVG;
      });
    });

    // Tabs
    const switchTab = (tabName) => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === tabName);
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `tab-${tabName}`);
      });
    };

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.getElementById("btn-edit-account").addEventListener("click", () => switchTab("account"));

    const refreshProfileStrip = () => {
      const id = document.getElementById("inp-login").value.trim() || "Setup required";
      const br = document.getElementById("sel-browser").value || "auto";
      document.getElementById("profile-login").textContent = id;
      document.getElementById("profile-meta").textContent = `${br} browser`;
    };

    const showBanner = (msg, isError = false) => {
      const b = document.getElementById("account-banner");
      if (!msg) {
        b.classList.add("hidden");
        b.textContent = "";
        return;
      }
      b.textContent = msg;
      b.classList.toggle("error", isError);
      b.classList.remove("hidden");
    };

    const collectAccount = () => ({
      login_id: document.getElementById("inp-login").value.trim(),
      login_password: document.getElementById("inp-password").value,
      groq_api_key: document.getElementById("inp-groq").value.trim(),
      browser: document.getElementById("sel-browser").value || "auto",
      groq_model: "auto",
      level_choice: selectedLevel,
      language_choice: selectedLanguage,
    });

    // Attach all button listeners immediately (never gated behind initial IPC await)
    document.getElementById("btn-save-account").addEventListener("click", async () => {
      const payload = collectAccount();
      if (!payload.login_id || !payload.login_password || !payload.groq_api_key) {
        showBanner("Please fill SkillRack Login ID, Password, and Groq API Key.", true);
        return;
      }
      showBanner("");
      try {
        const api = await waitForApi("save_account");
        await api.save_account(payload);
        refreshProfileStrip();
        switchTab("run");
      } catch (err) {
        showBanner(`Could not save settings: ${err}`, true);
      }
    });

    const setLaunchOverlay = (visible, msg = "Opening browser...") => {
      const ov = document.getElementById("launch-overlay");
      const lbl = document.getElementById("launch-status");
      if (lbl && msg) lbl.textContent = msg;
      if (ov) ov.classList.toggle("hidden", !visible);
    };

    document.getElementById("btn-cancel-launch").addEventListener("click", async () => {
      setLaunchOverlay(false);
      const api = await waitForApi("stop_bot");
      api.stop_bot();
    });

    document.getElementById("btn-start").addEventListener("click", async () => {
      const payload = collectAccount();
      if (!payload.login_id || !payload.login_password || !payload.groq_api_key) {
        showBanner("Please fill SkillRack Login ID, Password, and Groq API Key.", true);
        switchTab("account");
        return;
      }
      showBanner("");
      refreshProfileStrip();
      setLaunchOverlay(true, "Opening browser...");
      try {
        const api = await waitForApi("start_bot");
        await api.start_bot(payload);
      } catch (err) {
        setLaunchOverlay(false);
        showBanner(`Could not start ZeroRack: ${err}`, true);
        switchTab("account");
      }
    });

    document.getElementById("btn-minimize-bar").addEventListener("click", async () => {
      const api = await waitForApi("collapse_to_minibar");
      api.collapse_to_minibar();
    });
    document.getElementById("btn-dash-pause").addEventListener("click", async () => {
      const api = await waitForApi("toggle_pause");
      api.toggle_pause();
    });
    document.getElementById("btn-dash-stop").addEventListener("click", async () => {
      const api = await waitForApi("stop_bot");
      api.stop_bot();
    });
    document.getElementById("btn-clear-logs").addEventListener("click", async () => {
      const api = await waitForApi("clear_logs");
      await api.clear_logs();
      document.getElementById("log-output").innerHTML = "";
      lastLogCount = 0;
    });

    const api = await waitForApi("get_initial_state");
    let state = null;
    for (let attempt = 0; attempt < 5; attempt++) {
      try {
        state = await api.get_initial_state();
        if (state && state.settings) break;
      } catch (_err) {
        await new Promise((r) => setTimeout(r, 100));
      }
    }

    if (state && state.settings) {
      document.getElementById("inp-login").value = state.settings.login_id || "";
      document.getElementById("inp-password").value = state.settings.login_password || "";
      document.getElementById("inp-groq").value = state.settings.groq_api_key || "";
      document.getElementById("sel-browser").value = state.settings.browser || "auto";
      selectedLevel = state.settings.level_choice || "1";
      refreshLevelUI();
      selectedLanguage = state.settings.language_choice || "1";
      refreshLangUI();
    }
    refreshProfileStrip();

    if (state && state.needs_setup) {
      showBanner("First-time setup: enter your SkillRack login & Groq API key once.");
      switchTab("account");
    }

    // Sequential poll loop (never overlaps Pythonnet calls)
    const pollDashboard = async () => {
      try {
        if (apiReady) {
          const st = await api.poll_state();
          if (st.active_tab_request) {
            switchTab(st.active_tab_request);
          }
          if (st.account_error) {
            showBanner(st.account_error, true);
          }
          setLaunchOverlay(Boolean(st.launching), st.status || "Opening browser...");

          const pill = document.getElementById("dash-state-pill");
          const pillLbl = document.getElementById("dash-state-label");
          const idleRow = document.getElementById("idle-actions");
          const runRow = document.getElementById("running-actions");
          const pauseBtn = document.getElementById("btn-dash-pause");

          if (st.running) {
            idleRow.classList.add("hidden");
            runRow.classList.remove("hidden");
            if (st.paused) {
              pill.className = "state-pill paused";
              pillLbl.textContent = "Paused";
              pauseBtn.textContent = "Resume (F8)";
            } else {
              pill.className = "state-pill running";
              pillLbl.textContent = "Running";
              pauseBtn.textContent = "Pause (F8)";
            }
          } else {
            runRow.classList.add("hidden");
            idleRow.classList.remove("hidden");
            pill.className = "state-pill idle";
            pillLbl.textContent = "Idle";
          }

          document.getElementById("logs-solved").textContent = `${st.solved} solved`;
          document.getElementById("logs-retried").textContent = `${st.retried} retried`;
          document.getElementById("logs-timer").textContent = fmtTime(st.elapsed_seconds);

          if (st.logs.length < lastLogCount) {
            document.getElementById("log-output").innerHTML = "";
            lastLogCount = 0;
          }
          if (st.logs.length > lastLogCount) {
            const box = document.getElementById("log-output");
            for (let i = lastLogCount; i < st.logs.length; i++) {
              const line = st.logs[i];
              const div = document.createElement("div");
              div.className = "log-line";
              if (line.startsWith("[Status]") || line.startsWith("[Progress]")) div.classList.add("status");
              else if (line.startsWith("[Nav]")) div.classList.add("nav");
              else if (/error|failed|❌/i.test(line)) div.classList.add("error");
              div.textContent = line;
              box.appendChild(div);
            }
            box.scrollTop = box.scrollHeight;
            lastLogCount = st.logs.length;
          }
        }
      } catch (_err) {}
      setTimeout(pollDashboard, 220);
    };
    setTimeout(pollDashboard, 220);
  };

  // ==================== MINI BAR INIT ====================
  const initMiniBar = async () => {
    const miniView = document.getElementById("minibar-view");
    miniView.classList.remove("hidden");

    const keypad = document.getElementById("mini-keypad");
    for (let n = 1; n <= 9; n++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "key-btn";
      btn.textContent = String(n);
      btn.addEventListener("click", async () => {
        const bridge = await waitForApi("send_nav_key_num");
        bridge.send_nav_key_num(n);
      });
      keypad.appendChild(btn);
    }

    document.addEventListener("keydown", async (e) => {
      const k = (e.key || "").toLowerCase();
      if (/^[0-9]$/.test(k)) {
        const bridge = await waitForApi("send_nav_key_num");
        bridge.send_nav_key_num(Number(k));
      }
    });

    let lastMiniPaused = null;
    const stopDrag = (el) => {
      ["pointerdown", "mousedown", "touchstart"].forEach((ev) => {
        el.addEventListener(ev, (e) => e.stopPropagation());
      });
    };
    document.querySelectorAll(".mini-controls button").forEach(stopDrag);

    document.getElementById("btn-mini-pause").addEventListener("click", async () => {
      const bridge = await waitForApi("toggle_pause");
      bridge.toggle_pause();
    });
    document.getElementById("btn-mini-skip").addEventListener("click", async () => {
      const bridge = await waitForApi("skip_challenge");
      bridge.skip_challenge();
    });
    document.getElementById("btn-mini-expand").addEventListener("click", async () => {
      const bridge = await waitForApi("expand_to_dashboard");
      bridge.expand_to_dashboard();
    });
    document.getElementById("btn-mini-stop").addEventListener("click", async () => {
      const bridge = await waitForApi("stop_bot");
      bridge.stop_bot();
    });

    const api = await waitForApi("poll_state");

    const renderPicker = (options, stepIndex) => {
      const wrap = document.getElementById("mini-picker-wrap");
      const list = document.getElementById("mini-picker-list");
      list.innerHTML = "";

      if (!options || options.length === 0) {
        wrap.classList.add("hidden");
        api.resize_minibar(86);
        return;
      }

      wrap.classList.remove("hidden");
      options.forEach((item) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "picker-row";
        let badgeHtml = `<span class="picker-badge"></span>`;
        let metaHtml = "";

        if (item.completed) {
          btn.classList.add("completed");
          badgeHtml = `<span class="picker-badge">✓</span>`;
        } else if (item.in_progress) {
          btn.classList.add("in-progress");
          badgeHtml = `<span class="picker-badge">◐</span>`;
          metaHtml = `<span class="picker-meta">${item.solved > 0 ? `${item.solved} solved` : "in progress"}</span>`;
        }

        const titleSpan = document.createElement("span");
        titleSpan.textContent = `${item.display}. ${item.title}`;
        btn.innerHTML = badgeHtml;
        btn.appendChild(titleSpan);
        if (metaHtml) {
          btn.insertAdjacentHTML("beforeend", metaHtml);
        }
        btn.addEventListener("click", () => {
          if (item.index >= 0) {
            api.send_nav_choice(item.index, `${item.display}. ${item.title}`);
          }
        });
        if (stepIndex === 2 || stepIndex === 3) {
          btn.title = "Click to open · Right-click to toggle ✓";
          btn.addEventListener("contextmenu", (e) => {
            e.preventDefault();
            api.toggle_picker_item_completed(stepIndex, item.title);
          });
        }
        list.appendChild(btn);
      });

      const pickerH = Math.min(184, options.length * 37 + 16);
      api.resize_minibar(86 + pickerH);
    };

    const pollMini = async () => {
      try {
        if (apiReady) {
          const st = await api.poll_state();
          const statusEl = document.getElementById("mini-status");
          const dotEl = document.getElementById("mini-dot");
          statusEl.textContent = st.status || "Running...";
          dotEl.className = `mini-dot ${classifyDot(st.status)}`;

          const statsEl = document.getElementById("mini-stats");
          const t = fmtTime(st.elapsed_seconds);
          statsEl.textContent = st.retried > 0
            ? `${st.solved} solved · ${st.retried} retry · ${t}`
            : `${st.solved} solved · ${t}`;
          statsEl.classList.toggle("has-solved", st.solved > 0);

          const pauseBtn = document.getElementById("btn-mini-pause");
          const isPaused = Boolean(st.paused);
          if (isPaused !== lastMiniPaused) {
            lastMiniPaused = isPaused;
            pauseBtn.innerHTML = isPaused ? PLAY_SVG : PAUSE_SVG;
            pauseBtn.classList.toggle("paused", isPaused);
          }

          const optKey = JSON.stringify({ s: st.options_step, o: st.options });
          if (optKey !== lastOptionsKey) {
            lastOptionsKey = optKey;
            renderPicker(st.options, st.options_step);
          }
        }
      } catch (_err) {}
      setTimeout(pollMini, 180);
    };
    setTimeout(pollMini, 180);
  };

  if (mode === "minibar") {
    initMiniBar();
  } else {
    initDashboard();
  }
})();
