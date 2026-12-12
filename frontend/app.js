// แอปหน้าเดียว (SPA) เขียนด้วย vanilla JavaScript ล้วนๆ ไม่มี React/build step
// ทำงานคู่กับ backend Python ที่อยู่ origin เดียวกัน (ไม่ต้องกังวลเรื่อง CORS)

const API_BASE = "/api";
const app = document.getElementById("app");

// v20 การเลือกเรื่องเก็บข้อมูลวิจัย {research_consent, age_band, guardian_ack} (null = ยังไม่ได้เลือก)
function loadResearchChoice() {
  try { return JSON.parse(localStorage.getItem("research_choice") || "null"); } catch (e) { return null; }
}
function hasConsent() {
  // demo = เวอร์ชันทดลองบนเว็บ (ไม่เก็บข้อมูลวิจัย ข้อมูลอยู่ในเบราว์เซอร์เท่านั้น จึงข้ามหน้ายินยอม)
  return !!(state.research && (state.research.research_consent === true || state.research.demo === true));
}
// v38 ครั้งแรกที่ใช้: ทำ 9Q -> คุยกับแชทบอท -> กด "จบการคุยและดูผล" -> หน้าผล (ระหว่างนั้นไปหน้าอื่นไม่ได้)
// เก็บขั้นไว้ในเครื่อง ปิดแอปแล้วเปิดใหม่ก็ทำต่อจากขั้นเดิม {stage: "assessment"|"chat", assessment_id, risk, chatRisk}
function obKey() { return state.user ? `onboarding:${state.user.user_id}` : null; }
function getOb() {
  const k = obKey(); if (!k || !state.token) return null;
  try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return state.obMem || null; }
}
function setOb(ob) {
  state.obMem = ob; const k = obKey(); if (!k) return;
  try { ob ? localStorage.setItem(k, JSON.stringify(ob)) : localStorage.removeItem(k); } catch (e) { /* ใช้ในหน่วยความจำ */ }
}
function saveResearchChoice(choice) {
  state.research = choice;
  try { localStorage.setItem("research_choice", JSON.stringify(choice)); } catch (e) { /* ใช้ต่อในหน่วยความจำ */ }
}

const state = {
  research: loadResearchChoice(),
  token: localStorage.getItem("token") || null,
  user: JSON.parse(localStorage.getItem("user") || "null"),
  view: "login",
  params: {},
};

const SEVERITY_BADGE = { none: "badge-none", mild: "badge-mild", moderate: "badge-moderate", severe: "badge-severe" };
const SEVERITY_LABEL = { none: "ไม่มีอาการ", mild: "ระดับน้อย", moderate: "ระดับปานกลาง", severe: "ระดับรุนแรง" };
const DAY_LABELS = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];

// ---------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------
function setAuth(token, user) {
  state.token = token;
  state.user = user;
  localStorage.setItem("token", token);
  localStorage.setItem("user", JSON.stringify(user));
}

function logout() {
  state.token = null;
  state.user = null;
  localStorage.removeItem("token");
  localStorage.removeItem("user");
  navigate("login");
}

async function api(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const res = await fetch(API_BASE + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));

  // เคยเกิดปัญหาว่า token เก่าที่ค้างอยู่ใน localStorage (เช่น เซิร์ฟเวอร์ถูกรีสตาร์ทด้วย
  // ฐานข้อมูลใหม่ หรือ session หมดอายุ) ทำให้ navbar ยังโชว์เหมือนล็อกอินอยู่ (เพราะแค่เช็คว่ามี
  // token เก็บไว้ไหม ไม่ได้เช็คว่า token นั้นยังใช้ได้จริงหรือเปล่า) แต่พอเรียก API จริงกลับโดน
  // ปฏิเสธ ทำให้หน้าจอค้างอยู่ในสภาพ "ดูเหมือนล็อกอินแต่ใช้งานไม่ได้จริง" — ถ้าเจอ 401 ระหว่างที่มี
  // token อยู่ (และไม่ใช่หน้า auth เอง เช่น login ผิดรหัสผ่าน) ให้เคลียร์ค่าที่ค้างแล้วพากลับไป
  // หน้าล็อกอินให้เลย จะได้ไม่งงว่าทำไมกดอะไรก็บอกว่าให้ล็อกอินทั้งที่หน้าตาเหมือนล็อกอินอยู่
  if (res.status === 401 && state.token && !path.startsWith("/auth/")) {
    state.token = null;
    state.user = null;
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    navigate("login");
    throw new Error("เซสชันหมดอายุหรือไม่ถูกต้อง กรุณาเข้าสู่ระบบอีกครั้ง");
  }

  if (!res.ok) throw new Error(data.error || "เกิดข้อผิดพลาด กรุณาลองใหม่อีกครั้ง");
  return data;
}

function navigate(view, params = {}) {
  if (typeof stopExerciseTimer === "function") stopExerciseTimer(); // v31 ออกจากแบบฝึก -> หยุดตัวจับเวลา
  state.view = view;
  state.params = params;
  render();
  window.scrollTo(0, 0);
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function fmtDate(iso, opts = { dateStyle: "long" }) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("th-TH", opts);
}

// ป้ายข้อความลอย (toast) ที่โผล่มาแป๊บนึงแล้วหายไปเอง — ต่อ DOM เข้ากับ document.body ตรงๆ
// (ไม่ผ่าน wrap()/app.innerHTML) เพื่อไม่ให้หายไปก่อนเวลาถ้ามีการ re-render หน้าเกิดขึ้นระหว่างนั้น
function showToast(message, durationMs = 3200) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  document.body.appendChild(toast);

  requestAnimationFrame(() => toast.classList.add("toast-show")); // บังคับ reflow ก่อนเพื่อให้ transition ทำงาน

  setTimeout(() => {
    toast.classList.remove("toast-show");
    toast.classList.add("toast-hide");
    setTimeout(() => toast.remove(), 350); // รอ transition จางหายจบก่อนค่อยลบออกจาก DOM จริงๆ
  }, durationMs);
}

function hotlineBannerHtml(message) {
  const text = message || "หากคุณกำลังรู้สึกไม่ปลอดภัยหรือมีความคิดทำร้ายตัวเอง คุณไม่ต้องเผชิญเรื่องนี้คนเดียว";
  return `
    <div class="hotline-banner" role="alert">
      <span class="icon" aria-hidden="true">☎️</span>
      <div class="text">${escapeHtml(text)} สายด่วนสุขภาพจิต 1323 พร้อมรับฟังตลอด 24 ชั่วโมง ไม่มีค่าใช้จ่าย</div>
      <a class="call-btn" href="tel:1323">โทร 1323</a>
    </div>`;
}

// ปุ่ม action cards จาก user_response.action_cards ของ backend (สายด่วน / ดูแลตัวเอง / ไปทำแบบประเมิน)
function actionCardsHtml(cards) {
  if (!cards || cards.length === 0) return "";
  const items = cards
    .map((c) => {
      if (c.type === "HOTLINE" && c.contact_number) {
        const tel = c.contact_number.replace(/[^0-9]/g, "");
        return `<a class="action-card action-hotline" href="tel:${tel}">☎️ ${escapeHtml(c.title)}<span class="num">${escapeHtml(c.contact_number)}</span></a>`;
      }
      if (c.type === "PHQ9_ASSESSMENT") {
        return `<a class="action-card" href="#" data-nav="assessment">📋 ${escapeHtml(c.title)}</a>`;
      }
      if (c.type === "SELF_CARE") {
        return `<details class="action-card action-selfcare">
            <summary>🌬️ ${escapeHtml(c.title)}</summary>
            <p>หายใจเข้าทางจมูกช้าๆ นับ 1-2-3-4 กลั้นไว้นับ 1-2 แล้วค่อยๆ ผ่อนออกทางปาก นับ 1-2-3-4-5-6 ทำสัก 5 รอบ สังเกตว่าไหล่และมือค่อยๆ คลายลง</p>
            <a href="#" data-nav="exercises">ฝึกแบบมีวงกลมช่วยจับจังหวะ ›</a>
          </details>`;
      }
      return "";
    })
    .join("");
  return `<div class="action-cards">${items}</div>`;
}

function navbarHtml() {
  if (!state.token) return "";
  const ob = getOb();
  if (ob) {
    return `
    <header class="navbar onboard-bar">
      <span class="brand">🌿 PSYNEST</span>
      <span class="onboard-steps" aria-label="ขั้นตอนเริ่มใช้งาน">
        <span class="${ob.stage === "assessment" ? "on" : "done"}">1 แบบประเมิน</span>
        <span class="${ob.stage === "chat" ? "on" : ""}">2 คุยกับแชทบอท</span>
        <span>3 ดูผล</span>
      </span>
      <nav><button data-action="logout">ออกจากระบบ</button></nav>
    </header>`;
  }
  const item = (view, label) => `<a href="#" data-nav="${view}" class="${state.view === view ? "active" : ""}">${label}</a>`;
  const anonymousBadge = state.user?.is_anonymous
    ? `<span class="badge badge-anonymous" title="บัญชีนี้ไม่ผูกกับอีเมลหรือชื่อจริง ถ้าล้างข้อมูลเบราว์เซอร์จะกลับเข้าบัญชีนี้ไม่ได้อีก">🕶️ โหมดไม่ระบุตัวตน</span>`
    : "";
  return `
    <header class="navbar">
      <a href="#" data-nav="dashboard" class="brand">🌿 PSYNEST</a>
      ${anonymousBadge}
      <nav>
        ${item("dashboard", "หน้าหลัก")}
        ${item("assessment", "ทำแบบประเมิน")}
        ${item("history", "ประวัติ")}
        ${item("chat", "แชทบอท")}
        ${item("journal", "บันทึก")}
        ${item("calendar", "ปฏิทิน")}
        ${item("exercises", "ฝึกใจ")}
        ${item("settings", "ตั้งค่า")}
        <button data-action="tour" title="ดูวิธีใช้แอปอีกครั้ง">❔ คู่มือ</button>
        <button data-action="logout">ออกจากระบบ</button>
      </nav>
    </header>`;
}

function wrap(innerHtml) {
  app.innerHTML = `<div class="app-shell">${navbarHtml()}${innerHtml}</div>`;
  bindGlobalEvents();
}

function bindGlobalEvents() {
  app.querySelectorAll("[data-nav]").forEach((el) =>
    el.addEventListener("click", (e) => {
      e.preventDefault();
      navigate(el.dataset.nav);
    })
  );
  const logoutBtn = app.querySelector('[data-action="logout"]');
  if (logoutBtn) logoutBtn.addEventListener("click", logout);
  const tourBtn = app.querySelector('[data-action="tour"]');
  if (tourBtn) tourBtn.addEventListener("click", () => startTour());
}

// ---------------------------------------------------------------------
// render dispatcher
// ---------------------------------------------------------------------
function render() {
  if (!state.token && !["login", "register", "consent", "forgot", "reset"].includes(state.view)) {
    state.view = "login";
  }
  // v37 ต้องยินยอมก่อนใช้งานเท่านั้น (ยกเว้นหน้าลืมรหัส/ตั้งรหัสใหม่ จากลิงก์ในอีเมล)
  if (!hasConsent() && !["forgot", "reset"].includes(state.view)) state.view = "consent";
  // v37 ผู้ดูแลรีเซ็ตรหัสให้ -> ต้องตั้งรหัสใหม่ก่อนใช้ต่อ
  if (state.token && state.user && state.user.must_change_password && state.view !== "consent") state.view = "changepw";
  // v38 ครั้งแรก: ต้องทำให้ครบก่อน (แบบประเมิน -> แชทบอท) ไปหน้าอื่นยังไม่ได้
  const ob = getOb();
  if (ob && !["consent", "changepw"].includes(state.view)) {
    const allowed = ob.stage === "assessment" ? ["assessment"] : ["chat", "onboardsafety"];
    if (!allowed.includes(state.view)) { state.view = allowed[0]; state.params = ob.stage === "assessment" ? { welcome: "first" } : {}; }
  }
  const renderers = {
    consent: renderConsent,
    login: renderLogin,
    register: renderRegister,
    forgot: renderForgot,
    reset: renderReset,
    changepw: renderChangePassword,
    recoverycode: renderRecoveryCode,
    onboardsafety: renderOnboardSafety,
    dashboard: renderDashboard,
    assessment: renderAssessment,
    result: renderResult,
    history: renderHistory,
    chat: renderChat,
    journal: renderJournal,
    calendar: renderCalendar,
    exercises: renderExercises,
    settings: renderSettings,
  };
  (renderers[state.view] || renderLogin)();
}

// ---------------------------------------------------------------------
// v20 หน้าขอความยินยอมเก็บข้อมูลเพื่อการวิจัย (แสดงก่อนเริ่มใช้ครั้งแรก)
// ---------------------------------------------------------------------
function renderConsent() {
  app.innerHTML = `
    <div class="app-shell" style="padding-top:2rem">
      <div class="card">
        <h1>ข้อตกลงการเก็บข้อมูลก่อนเริ่มใช้งาน "PSYNEST"</h1>
        <p class="subtitle">แอปพลิเคชัน "PSYNEST" เป็นระบบต้นแบบเพื่อการวิจัยในโครงงานวิทยาศาสตร์ มิใช่บริการช่วยเหลือทางการแพทย์จริง ทางคณะผู้จัดทำขออนุญาตเก็บข้อมูลการใช้งานเพื่อประเมินประสิทธิภาพของแชทบอท โดยมีรายละเอียดดังนี้</p>
        <div class="consent-box">
          <p>• ข้อมูลที่จัดเก็บ: ข้อความแชทและบันทึกความรู้สึก ระดับอารมณ์ที่เลือก คำตอบของแชทบอท ผลแบบประเมิน 9Q และคะแนนความพึงพอใจ (ระบบจะลบข้อมูลส่วนตัวที่อาจปรากฏในข้อความ เช่น ชื่อ เบอร์โทร อีเมล ไลน์ และชื่อสถานศึกษา ออกโดยอัตโนมัติ)</p>
          <p>• ข้อมูลที่ไม่นำมาใช้ในการวิจัย: ข้อมูลบัญชีจากการสมัครสมาชิก (ชื่อ/ชื่อเล่น วันเกิด เพศ อีเมล และรหัสผ่าน) รวมถึงรหัสบัญชีจริง โดยระบบจะแยกเก็บและใช้รหัสสุ่ม (Anonymous ID) แทนทั้งหมดเพื่อไม่ให้ระบุตัวตนได้</p>
          <p>• ผู้เข้าถึงข้อมูล: เฉพาะคณะผู้พัฒนาโครงงานและอาจารย์ที่ปรึกษา เพื่อใช้ในการวัดผลโครงงานเท่านั้น</p>
          <p id="consent-ai" hidden>• การใช้ AI ภายนอก: ระบบจะส่งข้อความแชทและคำตอบแบบประเมิน 9Q (ที่ลบข้อมูลส่วนตัวตามข้างต้นออกแล้ว) ไปยังบริการ AI ของ Google (Gemini) เพื่อช่วยตรวจความเสี่ยง ช่วยค้นหาแนวทางการตอบที่ตรงกับความหมายของข้อความ (แปลงข้อความเป็นตัวเลขเพื่อเทียบความคล้าย) และช่วยเลือกหรือเรียบเรียงคำตอบของแชทบอท ข้อความส่วนนี้อยู่ภายใต้เงื่อนไขการใช้บริการของ Google ซึ่งอาจนำไปใช้ปรับปรุงบริการของ Google ได้ ทั้งนี้ ข้อความในกรณีฉุกเฉินจะตอบด้วยข้อความที่คณะผู้จัดทำเขียนไว้ล่วงหน้าเสมอ ไม่ให้ AI เขียนเอง</p>
          <p>• สิทธิ์ของผู้ใช้งาน: การใช้งานแอปนี้ต้องให้ความยินยอมก่อน ท่านถอนความยินยอมได้ทุกเมื่อที่หน้า "ตั้งค่า" เมื่อถอนแล้ว ระบบจะหยุดเก็บข้อมูลทันทีและออกจากระบบ</p>
          <p>• กรณีฉุกเฉิน: หากพบข้อความที่อาจไม่ปลอดภัย ระบบจะแสดงเบอร์สายด่วนฉุกเฉินให้ทันที ทั้งนี้ ไม่มีเจ้าหน้าที่เฝ้าติดตามข้อความแบบเรียลไทม์ หากต้องการความช่วยเหลือเร่งด่วน กรุณาติดต่อสายด่วนสุขภาพจิต <strong>1323</strong> หรือ <strong>1669</strong></p>
        </div>
        <fieldset class="field consent-age">
          <legend>อายุของคุณ</legend>
          <label class="radio"><input type="radio" name="age_band" value="under18" id="age-under18" /> ต่ำกว่า 18 ปี</label>
          <label class="radio"><input type="radio" name="age_band" value="18plus" id="age-18plus" /> 18 ปีขึ้นไป</label>
        </fieldset>
        <div class="field field-checkbox" id="guardian-row" hidden>
          <input type="checkbox" id="guardian_ack" />
          <label for="guardian_ack" style="margin:0">ผู้ปกครองของฉันรับทราบและอนุญาตให้เข้าร่วมแล้ว</label>
        </div>
        <div class="field field-checkbox">
          <input type="checkbox" id="research_consent" />
          <label for="research_consent" style="margin:0">ฉันอ่านแล้ว และยินยอมให้เก็บข้อมูลตามที่เขียนไว้ด้านบน</label>
        </div>
        <p class="error-text" id="consent-error" hidden></p>
        <button class="btn btn-block" id="consent-yes" type="button" disabled>ยินยอมและเริ่มใช้</button>
        <!-- v37 ต้องยินยอมจึงใช้งานได้ (ผู้พัฒนาขอ) แต่บอกทางออกไว้ชัดเจน และถอนได้ที่หน้าตั้งค่า -->
        <p class="consent-exit">ถ้าไม่ยินยอม ปิดหน้านี้ได้เลย ระบบยังไม่ได้เก็บข้อมูลใดๆ ของคุณ</p>
      </div>
    </div>`;
  const q = (sel) => app.querySelector(sel);
  const ageBand = () => (q("#age-under18").checked ? "under18" : q("#age-18plus").checked ? "18plus" : null);
  const update = () => {
    const band = ageBand();
    q("#guardian-row").hidden = band !== "under18";
    q("#consent-yes").disabled = !(q("#research_consent").checked && (band === "18plus" || (band === "under18" && q("#guardian_ack").checked)));
  };
  ["#age-under18", "#age-18plus", "#guardian_ack", "#research_consent"].forEach((s) => q(s).addEventListener("change", update));
  // v42 บอกผู้ใช้ก่อนยินยอม ถ้าเซิร์ฟเวอร์ตั้ง GEMINI_API_KEY ไว้ (ข้อความจะถูกส่งไปให้ Google ช่วย)
  api("GET", "/health").then((h) => { if (h && h.ai_mode === "gemini" && q("#consent-ai")) q("#consent-ai").hidden = false; }).catch(() => {});
  const done = async (choice) => {
    saveResearchChoice(choice);
    if (state.token) {
      await api("PUT", "/research/consent", choice).catch(() => {});
      navigate("dashboard");
    } else navigate("login");
  };
  q("#consent-yes").addEventListener("click", () => done({ research_consent: true, age_band: ageBand(), guardian_ack: q("#guardian_ack").checked }));
}

// ---------------------------------------------------------------------
// Login / Register
// ---------------------------------------------------------------------
function renderLogin() {
  app.innerHTML = `
    <div class="app-shell" style="padding-top:3rem">
      <div class="card">
        <h1>เข้าสู่ระบบ</h1>
        <p class="subtitle">ยินดีต้อนรับกลับมา</p>
        <form id="login-form" method="post" action="#">
          <div class="field"><label for="login-email">อีเมล</label><input id="login-email" type="email" name="email" required autocomplete="username" inputmode="email" /></div>
          <div class="field"><label for="login-password">รหัสผ่าน</label><input id="login-password" type="password" name="password" required autocomplete="current-password" /></div>
          <div class="field field-checkbox">
            <input type="checkbox" name="remember" id="login-remember" checked />
            <label for="login-remember" style="margin:0">จดจำฉันไว้ (ไม่ต้องเข้าสู่ระบบใหม่ 30 วัน) ไม่ควรติ๊กถ้าใช้เครื่องร่วมกับคนอื่น</label>
          </div>
          <p class="error-text" id="form-error" hidden></p>
          <button class="btn btn-block" type="submit">เข้าสู่ระบบ</button>
        </form>
        <p class="link-row"><a href="#" data-nav="forgot">ลืมรหัสผ่าน?</a></p>
        <p class="link-row" style="margin-top:0.4rem">ยังไม่มีบัญชี? <a href="#" data-nav="register">สมัครสมาชิก</a></p>
      </div>
    </div>`;
  bindGlobalEvents();

  app.querySelector("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const errorEl = app.querySelector("#form-error");
    errorEl.hidden = true;
    try {
      const data = await api("POST", "/auth/login", { email: form.get("email"), password: form.get("password"), remember: form.get("remember") === "on" });
      setAuth(data.token, data.user);
      if (state.research) await api("PUT", "/research/consent", state.research).catch(() => {});
      await afterAuth();
    } catch (err) {
      errorEl.textContent = err.message;
      errorEl.hidden = false;
    }
  });
}

// v37 หลังเข้าสู่ระบบ: ถ้ายังไม่เคยทำ 9Q หรือทำครั้งล่าสุดนานกว่า 14 วัน ให้ทำแบบประเมินก่อน
// v38 ครั้งแรก (ยังไม่เคยทำ 9Q): เริ่มขั้นตอนครั้งแรก / ครั้งต่อๆ ไป: ไปหน้าหลัก เลือกเองได้ตามสบาย
async function afterAuth() {
  if (state.user && state.user.must_change_password) return navigate("changepw");
  if (getOb()) return render(); // ทำขั้นตอนครั้งแรกค้างไว้ -> ทำต่อจากขั้นเดิม
  const list = await api("GET", "/assessments").catch(() => null);
  if (Array.isArray(list) && list.length === 0) {
    setOb({ stage: "assessment" });
    return navigate("assessment", { welcome: "first" });
  }
  navigate("dashboard");
}

// v38 ครั้งแรก + คำตอบ 9Q เสี่ยง (ข้อ 9 หรือระดับรุนแรง): ให้เห็นสายด่วนก่อนเข้าแชท
function renderOnboardSafety() {
  wrap(`
    <h1>ก่อนไปคุยกันต่อ</h1>
    ${hotlineBannerHtml("ขอบคุณที่ตอบตามจริงนะครับ คำตอบของคุณบอกว่าช่วงนี้คุณอาจกำลังแบกเรื่องหนักมาก ถ้าตอนนี้รู้สึกไม่ปลอดภัย โทรหาคนที่พร้อมช่วยได้เลย")}
    <div class="card">
      <p style="margin-top:0">ถ้าตอนนี้อยู่ในอันตราย โทร 1669 หรือบอกคนที่อยู่ใกล้ตัวทันที</p>
      <p>ถ้ายังปลอดภัยอยู่ ไปคุยกับ PSYNEST ต่อได้เลย ผลแบบประเมินจะแสดงหลังคุยเสร็จ</p>
      <a class="btn btn-block" href="#" data-nav="chat">ไปคุยกับแชทบอท</a>
    </div>`);
}

function authCard(inner) {
  app.innerHTML = `<div class="app-shell" style="padding-top:3rem"><div class="card">${inner}</div></div>`;
  bindGlobalEvents();
}

// v64 รหัสกู้คืน: แสดงครั้งเดียว ให้ผู้ใช้คัดลอก/ดาวน์โหลดเก็บไว้ (เซิร์ฟเวอร์เก็บแค่ hash)
function recoveryCodeHtml(code) {
  return `<div class="recovery-box">
      <p style="margin-top:0"><strong>รหัสกู้คืนของคุณ</strong> ใช้ตั้งรหัสผ่านใหม่เองตอนลืมรหัสผ่าน</p>
      <p class="recovery-code" id="recovery-code">${escapeHtml(code)}</p>
      <div class="recovery-actions">
        <button class="btn btn-secondary" type="button" id="recovery-copy">📋 คัดลอก</button>
        <button class="btn btn-secondary" type="button" id="recovery-save">💾 บันทึกเป็นไฟล์</button>
      </div>
      <p class="subtitle" style="font-size:0.85rem;margin-bottom:0">จดหรือแคปหน้าจอเก็บไว้ในที่ปลอดภัย ระบบจะไม่แสดงรหัสนี้อีก และไม่ให้ใครดู
        ถ้าทำหาย สร้างชุดใหม่ได้ในหน้าตั้งค่า</p>
    </div>`;
}
function bindRecoveryButtons(code, email) {
  const copy = app.querySelector("#recovery-copy"), save = app.querySelector("#recovery-save");
  if (copy) copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(code); showToast("คัดลอกรหัสกู้คืนแล้ว", 1500); }
    catch (e) { showToast("คัดลอกไม่ได้ ให้จดหรือแคปหน้าจอแทน", 2000); }
  });
  if (save) save.addEventListener("click", () => {
    const text = `PSYNEST รหัสกู้คืน\nอีเมล: ${email || ""}\nรหัสกู้คืน: ${code}\n\nใช้ที่หน้า "ลืมรหัสผ่าน" เพื่อตั้งรหัสผ่านใหม่ เก็บไว้ในที่ปลอดภัย ห้ามให้ใครดู\n`;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = "psynest-recovery-code.txt";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}

// v64 หลังสมัคร: ต้องยืนยันว่าเก็บรหัสกู้คืนแล้วก่อนไปต่อ
function renderRecoveryCode() {
  const code = state.recoveryCode;
  if (!code) return afterAuth();
  authCard(`
    <h1>เก็บรหัสกู้คืนไว้ก่อนนะครับ</h1>
    <p class="subtitle">ถ้าวันหนึ่งลืมรหัสผ่าน ใช้อีเมลกับรหัสนี้ตั้งรหัสผ่านใหม่ได้เองทันที</p>
    ${recoveryCodeHtml(code)}
    <label class="checkbox-row" style="display:flex;gap:0.5rem;align-items:flex-start;margin:1rem 0">
      <input type="checkbox" id="recovery-ack" /> <span>ฉันจด/บันทึกรหัสกู้คืนเก็บไว้แล้ว</span>
    </label>
    <button class="btn btn-block" type="button" id="recovery-continue" disabled>ไปต่อ</button>`);
  bindRecoveryButtons(code, state.user && state.user.email);
  const ack = app.querySelector("#recovery-ack"), go = app.querySelector("#recovery-continue");
  ack.addEventListener("change", () => { go.disabled = !ack.checked; });
  go.addEventListener("click", async () => { state.recoveryCode = null; await afterAuth(); });
}

function renderForgot() {
  authCard(`
    <h1>ลืมรหัสผ่าน</h1>
    <p class="subtitle">ใช้อีเมลที่สมัคร กับ<strong>รหัสกู้คืน</strong>ที่ได้ตอนสมัคร (รูปแบบ XXXX-XXXX-XXXX) ตั้งรหัสผ่านใหม่ได้เลย</p>
    <form id="recover-form" method="post" action="#">
      <div class="field"><label for="recover-email">อีเมล</label><input id="recover-email" type="email" name="email" required autocomplete="username" inputmode="email" /></div>
      <div class="field"><label for="recover-code">รหัสกู้คืน</label><input id="recover-code" name="code" required autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="XXXX-XXXX-XXXX" maxlength="20" /></div>
      ${newPasswordFields()}
      <p class="error-text" id="form-error" hidden></p>
      <button class="btn btn-block" type="submit">ตั้งรหัสผ่านใหม่</button>
    </form>
    <div id="recover-done" hidden></div>
    <details style="margin-top:1rem">
      <summary>ไม่มีรหัสกู้คืน / ทำหาย</summary>
      <p class="subtitle" style="font-size:0.88rem">ติดต่อผู้พัฒนาโครงงานหรือครูที่ปรึกษา ให้รีเซ็ตรหัสผ่านให้ จะได้รหัสชั่วคราวไปเข้าสู่ระบบ แล้วตั้งรหัสใหม่เอง</p>
      <form id="forgot-form">
        <p class="subtitle" style="font-size:0.88rem;margin-bottom:0.4rem">หรือขอลิงก์ตั้งรหัสใหม่ทางอีเมล (ใช้ได้ถ้าผู้พัฒนาเปิดระบบส่งอีเมลไว้)</p>
        <div class="field"><label for="forgot-email">อีเมล</label><input id="forgot-email" type="email" name="email" required autocomplete="email" /></div>
        <button class="btn btn-secondary btn-block" type="submit">ส่งลิงก์ทางอีเมล</button>
      </form>
      <div class="notice-box" id="forgot-done" role="status" hidden></div>
    </details>
    <p class="link-row"><a href="#" data-nav="login">← กลับไปหน้าเข้าสู่ระบบ</a></p>`);
  app.querySelector("#recover-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button[type=submit]"), err = app.querySelector("#form-error"), done = app.querySelector("#recover-done");
    err.hidden = true;
    try {
      const email = app.querySelector("#recover-email").value.trim();
      const password = readNewPassword();
      btn.disabled = true; btn.textContent = "กำลังบันทึก...";
      const data = await api("POST", "/auth/recover", { email, code: app.querySelector("#recover-code").value, password });
      e.target.hidden = true;
      done.innerHTML = `<div class="notice-box" role="status">${escapeHtml(data.message)}</div>${recoveryCodeHtml(data.recovery_code)}
        <a class="btn btn-block" href="#" data-nav="login" style="margin-top:1rem">ไปหน้าเข้าสู่ระบบ</a>`;
      done.hidden = false;
      bindRecoveryButtons(data.recovery_code, email);
      bindGlobalEvents();
    } catch (ex) {
      err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.textContent = "ตั้งรหัสผ่านใหม่";
    }
  });
  app.querySelector("#forgot-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button"), done = app.querySelector("#forgot-done");
    btn.disabled = true; btn.textContent = "กำลังส่ง...";
    try {
      const data = await api("POST", "/auth/forgot", { email: new FormData(e.target).get("email") });
      done.textContent = data.message; done.hidden = false; e.target.hidden = true;
    } catch (ex) {
      done.textContent = ex.message; done.hidden = false; btn.disabled = false; btn.textContent = "ส่งลิงก์ทางอีเมล";
    }
  });
}

function newPasswordFields() {
  return `<div class="field"><label for="pw1">รหัสผ่านใหม่ (อย่างน้อย 8 ตัวอักษร)</label><input id="pw1" type="password" minlength="8" required autocomplete="new-password" /></div>
    <div class="field"><label for="pw2">พิมพ์รหัสผ่านใหม่อีกครั้ง</label><input id="pw2" type="password" minlength="8" required autocomplete="new-password" /></div>`;
}
function readNewPassword() {
  const a = app.querySelector("#pw1").value, b = app.querySelector("#pw2").value;
  if (a.length < 8) throw new Error("รหัสผ่านใหม่ต้องมีอย่างน้อย 8 ตัวอักษร");
  if (a !== b) throw new Error("รหัสผ่านใหม่ทั้งสองช่องไม่ตรงกัน");
  return a;
}

function renderReset() {
  const token = state.params.token || state.resetToken || "";
  authCard(`
    <h1>ตั้งรหัสผ่านใหม่</h1>
    <p class="subtitle">ตั้งรหัสใหม่ที่จำได้ แล้วใช้เข้าสู่ระบบได้เลย</p>
    <form id="reset-form">${newPasswordFields()}
      <p class="error-text" id="form-error" hidden></p>
      <button class="btn btn-block" type="submit">บันทึกรหัสใหม่</button>
    </form>
    <div class="notice-box" id="reset-done" role="status" hidden></div>
    <p class="link-row"><a href="#" data-nav="login">← ไปหน้าเข้าสู่ระบบ</a> · <a href="#" data-nav="forgot">ขอลิงก์ใหม่</a></p>`);
  app.querySelector("#reset-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = app.querySelector("#form-error"), done = app.querySelector("#reset-done");
    err.hidden = true;
    try {
      const data = await api("POST", "/auth/reset", { token, password: readNewPassword() });
      state.resetToken = null;
      done.textContent = data.message; done.hidden = false; e.target.hidden = true;
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

// v37 เปลี่ยนรหัสผ่าน: บังคับหลังผู้ดูแลรีเซ็ตให้ หรือเลือกเองจากหน้าตั้งค่า
function renderChangePassword() {
  const forced = !!(state.user && state.user.must_change_password);
  const inner = `
    <h1>${forced ? "ตั้งรหัสผ่านใหม่ก่อนใช้งาน" : "เปลี่ยนรหัสผ่าน"}</h1>
    <p class="subtitle">${forced ? "ผู้ดูแลรีเซ็ตรหัสให้คุณแล้ว ตั้งรหัสใหม่ที่จำได้ก่อนนะครับ" : "เครื่องอื่นที่เข้าสู่ระบบไว้จะถูกออกจากระบบ"}</p>
    <form id="pw-form">
      <div class="field"><label for="pw0">${forced ? "รหัสชั่วคราวที่ได้รับ" : "รหัสผ่านปัจจุบัน"}</label><input id="pw0" type="password" required autocomplete="current-password" /></div>
      ${newPasswordFields()}
      <p class="error-text" id="form-error" hidden></p>
      <button class="btn btn-block" type="submit">บันทึกรหัสใหม่</button>
    </form>
    ${forced ? `<p class="link-row"><a href="#" data-action="logout">ออกจากระบบ</a></p>` : `<p class="link-row"><a href="#" data-nav="settings">← กลับไปหน้าตั้งค่า</a></p>`}`;
  if (forced) authCard(inner); else wrap(`<div class="card">${inner}</div>`);
  app.querySelector("#pw-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = app.querySelector("#form-error");
    err.hidden = true;
    try {
      const data = await api("POST", "/auth/change-password", { current_password: app.querySelector("#pw0").value, new_password: readNewPassword() });
      setAuth(data.token, { ...state.user, must_change_password: false });
      showToast("✅ เปลี่ยนรหัสผ่านแล้ว", 1500);
      if (forced) await afterAuth(); else navigate("settings");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

function renderRegister() {
  app.innerHTML = `
    <div class="app-shell" style="padding-top:3rem">
      <div class="card">
        <h1>สมัครสมาชิก</h1>
        <p class="subtitle">กรอกข้อมูลส่วนตัวเบื้องต้น เพื่อเริ่มดูแลสุขภาพใจไปด้วยกัน</p>
        <form id="register-form" method="post" action="#">
          <div class="field"><label>ชื่อ / ชื่อเล่นที่ใช้แสดงในแอป</label><input name="display_name" required /></div>
          <div class="field"><label>วันเกิด</label><input type="date" name="birth_date" /></div>
          <div class="field">
            <label>เพศ</label>
            <select name="gender">
              <option value="female">หญิง</option>
              <option value="male">ชาย</option>
              <option value="other">อื่นๆ</option>
              <option value="prefer_not_to_say" selected>ไม่ต้องการระบุ</option>
            </select>
          </div>
          <div class="field"><label for="reg-email">อีเมล (1 อีเมลสมัครได้ 1 บัญชี)</label><input id="reg-email" type="email" name="email" required autocomplete="username" inputmode="email" /></div>
          <div class="field"><label for="reg-password">รหัสผ่าน (อย่างน้อย 8 ตัวอักษร)</label><input id="reg-password" type="password" name="password" minlength="8" required autocomplete="new-password" /></div>
          <div class="field field-checkbox">
            <input type="checkbox" name="consent" id="consent" />
            <label for="consent" style="margin:0">ฉันยินยอมให้แอปเก็บและใช้ข้อมูลส่วนตัวและผลการประเมินของฉัน เพื่อวิเคราะห์และให้คำแนะนำด้านสุขภาพใจ</label>
          </div>
          <p class="error-text" id="form-error" hidden></p>
          <button class="btn btn-block" type="submit">สมัครสมาชิก</button>
        </form>
        <p class="link-row">มีบัญชีอยู่แล้ว? <a href="#" data-nav="login">เข้าสู่ระบบ</a></p>
      </div>
    </div>`;
  bindGlobalEvents();

  app.querySelector("#register-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const errorEl = app.querySelector("#form-error");
    errorEl.hidden = true;
    try {
      const data = await api("POST", "/auth/register", {
        display_name: form.get("display_name"),
        birth_date: form.get("birth_date") || null,
        gender: form.get("gender"),
        email: form.get("email"),
        password: form.get("password"),
        consent: form.get("consent") === "on",
        ...(state.research || {}),
      });
      setAuth(data.token, data.user);
      if (data.recovery_code) { state.recoveryCode = data.recovery_code; return navigate("recoverycode"); }
      await afterAuth();
    } catch (err) {
      errorEl.textContent = err.message;
      errorEl.hidden = false;
    }
  });
}

// ---------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------
// v30 หน้าหลักบอก "ทำอะไรต่อดี" ตามสถานะของผู้ใช้ (เรียงตามความสำคัญ แสดงไม่เกิน 2 ข้อ)
const REDO_DAYS = 14; // v31 แนะนำให้ทำ 9Q ซ้ำทุกกี่วัน (ใช้ค่าจากปฏิทินแจ้งเตือนถ้าตั้งไว้)

function daysSince(iso) {
  return Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
}

function isToday(iso) {
  const d = new Date(iso), t = new Date();
  return d.getFullYear() === t.getFullYear() && d.getMonth() === t.getMonth() && d.getDate() === t.getDate();
}

function nextSteps(latest, journal, redoDays = REDO_DAYS) {
  const steps = [];
  // ถ้าผลล่าสุดเสี่ยง หน้าหลักมีแถบโทร 1323 สีแดงอยู่ด้านบนแล้ว จึงไม่ซ้ำในกล่องนี้
  if (!latest) {
    steps.push({ icon: "📋", title: "เริ่มจากทำแบบประเมิน 9Q", text: "ใช้เวลาประมาณ 2 นาที 9 ข้อ จะได้รู้ว่าตอนนี้ใจเราเป็นยังไง", nav: "assessment", cta: "เริ่มทำแบบประเมิน" });
  } else if (daysSince(latest.completed_at) >= redoDays) {
    steps.push({ icon: "🔁", title: "ถึงเวลาทำแบบประเมินอีกครั้ง", text: `ครั้งล่าสุดทำไปเมื่อ ${daysSince(latest.completed_at)} วันก่อน ทำซ้ำเพื่อดูว่าใจเราเปลี่ยนไปยังไง`, nav: "assessment", cta: "ทำแบบประเมินอีกครั้ง" });
  }
  if (!journal.some((j) => isToday(j.created_at))) {
    steps.push({ icon: "📝", title: "วันนี้รู้สึกยังไงบ้าง?", text: "เลือกอารมณ์ของวันนี้ แล้วเขียนสั้นๆ สักบรรทัดก็ได้ ไม่มีใครตอบกลับ เป็นพื้นที่ของคุณเอง", nav: "journal", cta: "เขียนบันทึก" });
  }
  steps.push({ icon: "💬", title: "อยากระบายหรือขอคำแนะนำ", text: "ต้องการหาพื้นที่ระบายไหม", nav: "chat", cta: "คุยกับแชทบอท" });
  return steps;
}

function nextStepsHtml(steps) {
  return `<div class="card next-steps">
      <h2>วันนี้ทำอะไรต่อดี</h2>
      ${steps.slice(0, 2).map((st, i) => `
        <div class="next-step ${i === 0 ? "primary" : ""}">
          <span class="ns-icon" aria-hidden="true">${st.icon}</span>
          <div class="ns-body"><strong>${escapeHtml(st.title)}</strong><p>${escapeHtml(st.text)}</p></div>
          ${st.href ? `<a class="btn ${i === 0 ? "" : "btn-secondary"}" href="${st.href}">${escapeHtml(st.cta)}</a>`
                    : `<a class="btn ${i === 0 ? "" : "btn-secondary"}" href="#" data-nav="${st.nav}">${escapeHtml(st.cta)}</a>`}
        </div>`).join("")}
    </div>`;
}

async function renderDashboard() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  try {
    const [me, history, notifications, journal, rem] = await Promise.all([
      api("GET", "/users/me"),
      api("GET", "/assessments"),
      api("GET", "/notifications"),
      api("GET", "/journal").catch(() => []),
      api("GET", "/reminders").catch(() => null),
    ]);
    const latest = history[0] || null;
    // v31 แจ้งเตือนจากปฏิทินที่ยังไม่ได้ทำ (เรื่องละรายการล่าสุด)
    const unread = notifications.filter((n) => n.status !== "read");
    const seen = new Set();
    const alerts = unread.filter((n) => (seen.has(n.type) ? false : seen.add(n.type)));
    const assessSched = rem && rem.schedules.find((s) => s.kind === "assessment");
    const redoDays = assessSched && assessSched.enabled ? assessSched.interval_days : REDO_DAYS;

    wrap(`
      <h1>สวัสดีครับ ${escapeHtml(me.display_name)} 👋</h1>
      <p class="subtitle">มาดูแลสุขภาพใจของคุณไปด้วยกันวันนี้</p>

      ${latest && latest.self_harm_risk_flag ? hotlineBannerHtml("ผลการประเมินล่าสุดของคุณบ่งชี้ว่าอาจต้องการความช่วยเหลือ") : ""}

      ${alerts.map((n) => {
        const go = n.type === "assessment_reminder" ? "assessment" : n.type === "journal_reminder" ? "journal" : null;
        return `<div class="notice reminder-notice">
          <span>🔔 <strong>${escapeHtml(n.title)}</strong>${n.body ? `<br><small>${escapeHtml(n.body)}</small>` : ""}</span>
          <span class="notice-actions">${go ? `<a class="btn" href="#" data-go="${go}" data-nid="${n.notification_id}">ทำเลย</a>` : ""}
            <button class="skip-link" type="button" data-nid="${n.notification_id}" data-dismiss>ปิด</button></span></div>`;
      }).join("")}

      ${nextStepsHtml(nextSteps(latest, journal, redoDays)
        // มีกล่องแจ้งเตือนเรื่องนั้นอยู่ด้านบนแล้ว ไม่ต้องแนะนำซ้ำ (ถ้าไม่เหลืออะไรจะเหลือข้อแชทบอท)
        .filter((st) => !alerts.some((n) => n.type === `${st.nav}_reminder`)))}

      <div class="card">
        <h2>ผลการประเมินล่าสุด</h2>
        ${
          latest
            ? `<p style="margin-bottom:0.4rem">คะแนน <strong>${latest.total_score}/27</strong>
                <span class="badge ${SEVERITY_BADGE[latest.severity_level]}">${SEVERITY_LABEL[latest.severity_level]}</span></p>
               <p class="subtitle" style="margin-bottom:0.8rem">ทำเมื่อ ${fmtDate(latest.completed_at)}</p>
               <a href="#" class="btn btn-secondary" data-nav="history">ดูประวัติและกราฟ</a>`
            : `<p class="subtitle">คุณยังไม่เคยทำแบบประเมิน 9Q เลย ลองเริ่มทำดูได้เลยค่ะ</p>`
        }
      </div>

      <div class="card" style="display:flex;flex-direction:column;gap:0.75rem">
        <h2>เมนูทั้งหมด</h2>
        <a class="btn btn-secondary" href="#" data-nav="assessment">📋 ทำแบบประเมิน 9Q</a>
        <a class="btn btn-secondary" href="#" data-nav="chat">💬 คุยกับแชทบอท</a>
        <a class="btn btn-secondary" href="#" data-nav="journal">📝 บันทึกความรู้สึก</a>
        <a class="btn btn-secondary" href="#" data-nav="exercises">🧘 ฝึกดูแลใจ</a>
        <a class="btn btn-secondary" href="#" data-nav="calendar">📅 ปฏิทินและการแจ้งเตือน</a>
      </div>
    `);
    const markRead = (id) => api("PATCH", `/notifications/${id}/read`).catch(() => {});
    app.querySelectorAll("[data-go]").forEach((a) => a.addEventListener("click", async (e) => {
      e.preventDefault();
      // อ่านทุกรายการเรื่องเดียวกันที่ค้างอยู่
      await Promise.all(unread.filter((n) => n.type === `${a.dataset.go}_reminder`).map((n) => markRead(n.notification_id)));
      navigate(a.dataset.go);
    }));
    app.querySelectorAll("[data-dismiss]").forEach((b) => b.addEventListener("click", async () => {
      const type = alerts.find((n) => n.notification_id === b.dataset.nid).type;
      await Promise.all(unread.filter((n) => n.type === type).map((n) => markRead(n.notification_id)));
      b.closest(".reminder-notice").remove();
    }));
    maybeStartTour();
  } catch (err) {
    wrap(`<p class="error-text">${escapeHtml(err.message)}</p>`);
  }
}

// ---------------------------------------------------------------------
// Assessment
// ---------------------------------------------------------------------
async function renderAssessment() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  const { questions, options } = await api("GET", "/assessments/questions");
  const answers = {}; // question_no -> option_value

  function questionsHtml() {
    return questions
      .map(
        (q) => `
      <div class="question-block">
        <p class="q-text">${q.question_no}. ${escapeHtml(q.question_text_th)}</p>
        <div class="option-row">
          ${options
            .map(
              (o) => `<button type="button" class="option-pill ${answers[q.question_no] === o.option_value ? "selected" : ""}"
                        data-qno="${q.question_no}" data-value="${o.option_value}">${escapeHtml(o.option_text_th)}</button>`
            )
            .join("")}
        </div>
      </div>`
      )
      .join("");
  }

  function paint() {
    const answeredCount = Object.keys(answers).length;
    wrap(`
      ${state.params.welcome ? `<div class="notice-box welcome-9q">${state.params.welcome === "first"
        ? "👋 ยินดีต้อนรับ เริ่มใช้ครั้งแรกมี 3 ขั้น: ทำแบบประเมินสั้นๆ 9 ข้อ (ประมาณ 2 นาที) แล้วคุยกับ PSYNEST ต่อ เสร็จแล้วค่อยดูผล หลังจากนั้นเลือกใช้ส่วนไหนก็ได้ตามสบาย"
        : "👋 ยินดีต้อนรับกลับมา ครั้งล่าสุดที่ทำแบบประเมินผ่านมาเกิน 2 สัปดาห์แล้ว ลองทำอีกครั้งเพื่อดูว่าใจเราเปลี่ยนไปยังไง"}</div>` : ""}
      <h1>แบบประเมินโรคซึมเศร้า 9Q</h1>
      <p class="subtitle">เลือกคำตอบที่ตรงกับความรู้สึกของคุณในช่วง 2 สัปดาห์ที่ผ่านมามากที่สุด ทุกคำตอบเป็นความลับ</p>
      <div class="progress-bar"><div class="progress-fill" style="width:${(answeredCount / questions.length) * 100}%"></div></div>
      <div class="card" id="question-list">${questionsHtml()}</div>
      <p class="error-text" id="form-error" hidden></p>
      <button class="btn btn-block" id="submit-btn" ${answeredCount === questions.length ? "" : "disabled"}>
        ส่งคำตอบ (${answeredCount}/${questions.length})
      </button>
    `);

    app.querySelectorAll(".option-pill").forEach((btn) =>
      btn.addEventListener("click", () => {
        answers[Number(btn.dataset.qno)] = Number(btn.dataset.value);
        paint();
      })
    );

    const submitBtn = app.querySelector("#submit-btn");
    if (submitBtn) {
      submitBtn.addEventListener("click", async () => {
        submitBtn.disabled = true;
        submitBtn.textContent = "กำลังส่งและวิเคราะห์ผล...";
        try {
          const payload = { answers: Object.entries(answers).map(([question_no, option_value]) => ({ question_no: Number(question_no), option_value })) };
          const data = await api("POST", "/assessments", payload);
          showToast("🙏 ขอบคุณที่สละเวลาทำแบบประเมินนะคะ", 1000);
          const ob = getOb();
          if (ob && ob.stage === "assessment") {
            // v38 ครั้งแรก: ไปแชทบอทต่อเลย ผลค่อยดูหลังคุยเสร็จ (เสี่ยง -> เห็นสายด่วนก่อน)
            const risk = !!data.self_harm_risk_flag || data.severity_level === "severe";
            setOb({ stage: "chat", assessment_id: data.assessment_id, risk, chatRisk: false });
            navigate(risk ? "onboardsafety" : "chat");
          } else navigate("result", { id: data.assessment_id });
        } catch (err) {
          const errorEl = app.querySelector("#form-error");
          errorEl.textContent = err.message;
          errorEl.hidden = false;
          submitBtn.disabled = false;
          submitBtn.textContent = "ส่งคำตอบอีกครั้ง";
        }
      });
    }
  }

  paint();
}

// ---------------------------------------------------------------------
// Assessment result
// ---------------------------------------------------------------------
async function renderResult() {
  wrap(`<p class="subtitle">กำลังโหลดผลการประเมิน...</p>`);
  const data = await api("GET", `/assessments/${state.params.id}`);

  wrap(`
    <h1>ผลการประเมินของคุณ</h1>
    <p class="subtitle">ทำเมื่อ ${fmtDate(data.completed_at, { dateStyle: "long", timeStyle: "short" })}</p>
    ${state.params.afterChat ? `<div class="card first-summary">
      <h2>สรุปการเริ่มใช้งานครั้งแรก</h2>
      <p style="margin:0">ขอบคุณที่ทำแบบประเมินและ${state.params.sent ? `คุยกับ PSYNEST (${state.params.sent} ข้อความ) ` : "แวะมาที่หน้าแชท"}นะครับ
        ${state.params.sent ? (state.params.topics && state.params.topics.length ? ` เรื่องที่คุยถึง: ${state.params.topics.map(escapeHtml).join(", ")}` : " ระบบยังจับไม่ได้ชัดว่าคุยเรื่องอะไร ไม่เป็นไรเลยครับ") : ""}
        ${state.params.chatRisk ? " ระหว่างคุยมีบางข้อความที่ผมเป็นห่วง ถ้าตอนนี้รู้สึกไม่ปลอดภัย โทร 1323 ได้ตลอด 24 ชั่วโมง" : ""}
        ผลด้านล่างมาจากแบบประเมิน 9Q เป็นการคัดกรองเบื้องต้นเท่านั้น ไม่ใช่การวินิจฉัย</p>
    </div>${state.params.chatRisk && !data.self_harm_risk_flag ? hotlineBannerHtml("ระหว่างคุยมีข้อความที่น่าเป็นห่วง") : ""}` : ""}

    ${data.self_harm_risk_flag ? hotlineBannerHtml("คำตอบข้อ 9 ของคุณบ่งชี้ว่าคุณอาจกำลังมีความคิดทำร้ายตนเอง") : ""}
    ${actionCardsHtml(data.user_response && data.user_response.action_cards)}

    <div class="card">
      <h2>คะแนนรวม</h2>
      <p style="font-size:2rem;font-weight:700;margin:0 0 0.5rem">${data.total_score}<span style="font-size:1rem;color:var(--ink-soft);font-weight:400"> / 27</span></p>
      <span class="badge ${SEVERITY_BADGE[data.severity_level]}">${escapeHtml(data.severity_label)}</span>
    </div>

    <div class="card result-next">
      <p style="margin:0 0 0.7rem">ทำแบบประเมินเสร็จแล้ว 🙏 ไปหน้าหลักเพื่อเลือกว่าจะทำอะไรต่อ เช่น คุยกับแชทบอท เขียนบันทึก หรือฝึกหายใจ</p>
      <a class="btn btn-block" href="#" data-nav="dashboard">ไปหน้าหลัก เลือกทำอย่างอื่นต่อ</a>
    </div>

    ${
      data.analysis
        ? `<div class="card">
             <h2>บทวิเคราะห์จาก AI</h2>
             <p>${escapeHtml(data.analysis.summary_text)}</p>
             <h2 style="margin-top:1.2rem">คำแนะนำ</h2>
             <pre class="recommendation">${escapeHtml(data.analysis.recommendation_text)}</pre>
           </div>`
        : ""
    }

    <div class="card">
      <h2>คำตอบรายข้อ</h2>
      ${data.answers
        .map(
          (a) => `<div class="question-block">
            <p class="q-text" style="margin-bottom:0.2rem">${a.question_no}. ${escapeHtml(a.question_text_th)}</p>
            <p class="subtitle" style="margin:0">คำตอบ: ${escapeHtml(a.option_text_th)}</p>
          </div>`
        )
        .join("")}
    </div>

    <div style="display:flex;gap:0.75rem">
      <a class="btn" href="#" data-nav="chat">คุยกับแชทบอทต่อ</a>
      <a class="btn btn-secondary" href="#" data-nav="dashboard">กลับหน้าหลัก</a>
    </div>
  `);
}

// ---------------------------------------------------------------------
// History
// ---------------------------------------------------------------------
// v30 กราฟคะแนน 9Q ตามเวลา (SVG วาดเอง ไม่ต้องใช้ไลบรารี) แถบสีพื้นหลัง = ช่วงระดับตามเกณฑ์ 9Q
const LEVEL_BANDS = [
  { from: 0, to: 6, cls: "band-none", label: "ไม่มีอาการ" },
  { from: 7, to: 12, cls: "band-mild", label: "น้อย" },
  { from: 13, to: 18, cls: "band-moderate", label: "ปานกลาง" },
  { from: 19, to: 27, cls: "band-severe", label: "รุนแรง" },
];

function scoreChartHtml(itemsNewestFirst) {
  const items = itemsNewestFirst.slice().reverse(); // เก่า -> ใหม่ (ซ้ายไปขวา)
  const W = 420, H = 220, L = 28, R = 8, T = 8, B = 28; // กว้างพอดีจอมือถือ ตัวหนังสือไม่เล็กเกิน
  const pw = W - L - R, ph = H - T - B;
  const y = (v) => T + ph - (v / 27) * ph;
  const x = (i) => L + (items.length === 1 ? pw / 2 : (i / (items.length - 1)) * pw);
  const bands = LEVEL_BANDS.map((b) => {
    const top = y(b.to + (b.to === 27 ? 0 : 0.5)), bottom = y(b.from === 0 ? 0 : b.from - 0.5);
    return `<rect class="${b.cls}" x="${L}" y="${top}" width="${pw}" height="${bottom - top}"></rect>
            <text class="band-label" x="${W - R - 4}" y="${top + 13}" text-anchor="end">${b.label}</text>`;
  }).join("");
  const ticks = [0, 6, 12, 18, 27].map((v) => `<text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("");
  const line = items.length > 1 ? `<polyline class="score-line" points="${items.map((it, i) => `${x(i)},${y(it.total_score)}`).join(" ")}"></polyline>` : "";
  const step = Math.max(1, Math.ceil(items.length / 6)); // ป้ายวันที่ไม่เกิน ~6 อัน กันซ้อนกัน
  const dots = items.map((it, i) => `
      <circle class="score-dot ${it.self_harm_risk_flag ? "risk" : ""}" cx="${x(i)}" cy="${y(it.total_score)}" r="5">
        <title>${fmtDate(it.completed_at, { dateStyle: "medium" })}: ${it.total_score}/27${it.self_harm_risk_flag ? " (ข้อ 9 เสี่ยง)" : ""}</title>
      </circle>
      ${i % step === 0 || i === items.length - 1 ? `<text class="axis" x="${x(i)}" y="${H - 8}" text-anchor="${items.length === 1 ? "middle" : i === 0 ? "start" : i === items.length - 1 ? "end" : "middle"}">${new Date(it.completed_at).toLocaleDateString("th-TH", { day: "numeric", month: "short" })}</text>` : ""}`).join("");
  const latest = items[items.length - 1], first = items[0];
  const diff = latest.total_score - first.total_score;
  const trend = items.length < 2 ? "ทำแบบประเมินอีกครั้งในสัปดาห์หน้า เพื่อดูแนวโน้มว่าใจเราเปลี่ยนไปยังไง"
    : diff < 0 ? `คะแนนลดลง ${-diff} คะแนนจากครั้งแรก (คะแนนน้อยลง = อาการน้อยลง)`
    : diff > 0 ? `คะแนนเพิ่มขึ้น ${diff} คะแนนจากครั้งแรก ถ้ารู้สึกหนักขึ้น ลองคุยกับคนที่ไว้ใจหรือโทร 1323`
    : "คะแนนเท่ากับครั้งแรก";
  return `<div class="card">
      <h2>กราฟคะแนนตามเวลา</h2>
      <svg class="score-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="กราฟคะแนน 9Q ${items.length} ครั้ง ล่าสุด ${latest.total_score} จาก 27">
        ${bands}${ticks}${line}${dots}
      </svg>
      <p class="subtitle" style="margin:0.6rem 0 0">${escapeHtml(trend)} · จุดสีแดง = ข้อ 9 มีความเสี่ยง</p>
    </div>`;
}

function csvCell(v) {
  const t = String(v ?? "");
  return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
}

// v30 ดาวน์โหลดประวัติเป็นไฟล์ CSV (เปิดใน Excel / Google Sheets ได้ ใส่ BOM ให้ภาษาไทยไม่เพี้ยน)
async function downloadHistoryCsv() {
  const rows = await api("GET", "/assessments/export");
  const header = ["ครั้งที่", "วันที่", "เวลา", "คะแนนรวม (0-27)", "ระดับ", "ข้อ 9 มีความเสี่ยง"]
    .concat([1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => `ข้อ ${n}`));
  const lines = [header].concat(rows.map((r, i) => {
    const d = new Date(r.completed_at);
    return [i + 1, d.toLocaleDateString("th-TH"), d.toLocaleTimeString("th-TH", { hour: "2-digit", minute: "2-digit" }),
            r.total_score, r.severity_label || r.severity_level, r.self_harm_risk_flag ? "ใช่" : "ไม่"]
      .concat([1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => (r.answers || {})[n] ?? ""));
  }));
  const csv = "﻿" + lines.map((l) => l.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `jaidee_9Q_${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// g9 ประวัติการคุยกับแชทบอท: แต่ละบทสนทนาแสดงเรื่องที่เริ่มคุย ข้อความล่าสุด และปุ่ม "คุยต่อ"
function chatHistoryHtml(chats) {
  const rowsHtml = chats.length === 0
    ? `<div class="empty-state"><p>ยังไม่มีประวัติการคุยกับแชทบอท</p><a class="btn" href="#" data-nav="chat">เริ่มคุยกับแชทบอท</a></div>`
    : chats.map((c) => `
          <div class="history-item chat-history-item" data-conv="${escapeHtml(c.conversation_id)}" role="button" tabindex="0">
            <span class="chat-history-text">
              <span class="date">${fmtDate(c.last_message_at || c.started_at, { dateStyle: "medium", timeStyle: "short" })} · ${c.user_count} ข้อความ${c.status === "escalated" ? " · ⚠️ มีเรื่องที่ต้องดูแล" : ""}</span>
              <strong>${escapeHtml(c.first_user_message || "บทสนทนา")}</strong>
              ${c.last_message && c.last_message !== c.first_user_message ? `<span class="subtitle chat-history-last">ล่าสุด: ${escapeHtml(c.last_message)}</span>` : ""}
            </span>
            <span class="btn btn-secondary chat-history-go">คุยต่อ ›</span>
          </div>`).join("");
  return `
    <div class="card" id="chat-history">
      <div class="card-head"><h2 style="margin:0">ประวัติการคุยกับแชทบอท</h2></div>
      <p class="subtitle" style="margin-top:0">กด "คุยต่อ" เพื่อกลับไปคุยเรื่องเดิม ใจดีจะเห็นสิ่งที่เคยเล่าไว้ในบทสนทนานั้น</p>
      ${rowsHtml}
    </div>`;
}

async function renderHistory() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  const [items, chats] = await Promise.all([
    api("GET", "/assessments"),
    api("GET", "/chat/conversations").catch(() => []),
  ]);

  wrap(`
    <h1>ประวัติ</h1>
    <p class="subtitle">ผลการทำแบบประเมิน 9Q ทุกครั้ง และบทสนทนากับแชทบอทที่กลับไปคุยต่อได้</p>
    ${items.length > 0 ? scoreChartHtml(items) : ""}
    <div class="card">
      <div class="card-head">
        <h2 style="margin:0">ทุกครั้งที่ทำ</h2>
        ${items.length > 0 ? `<button class="btn btn-secondary" id="csv-btn" type="button">⬇️ ดาวน์โหลด CSV</button>` : ""}
      </div>
      <p class="error-text" id="csv-error" hidden></p>
      ${
        items.length === 0
          ? `<div class="empty-state"><p>ยังไม่มีประวัติการทำแบบประเมิน</p><a class="btn" href="#" data-nav="assessment">เริ่มทำแบบประเมินแรก</a></div>`
          : items
              .map(
                (item) => `
          <div class="history-item" data-nav="result" data-id="${item.assessment_id}">
            <span class="date">${fmtDate(item.completed_at, { dateStyle: "medium" })}${item.self_harm_risk_flag ? " · ⚠️ ต้องติดตาม" : ""}</span>
            <span><span class="score">${item.total_score}/27</span> <span class="badge ${SEVERITY_BADGE[item.severity_level]}">${SEVERITY_LABEL[item.severity_level]}</span></span>
          </div>`
              )
              .join("")
      }
    </div>
    ${chatHistoryHtml(Array.isArray(chats) ? chats : [])}
  `);

  app.querySelectorAll(".chat-history-item[data-conv]").forEach((el) => {
    const go = () => navigate("chat", { conversation_id: el.dataset.conv });
    el.addEventListener("click", go);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
  if (state.params && state.params.focus === "chat") {
    const box = app.querySelector("#chat-history");
    if (box) box.scrollIntoView({ block: "start" });
  }
  app.querySelectorAll(".history-item[data-id]").forEach((el) =>
    el.addEventListener("click", () => navigate("result", { id: el.dataset.id }))
  );
  const csvBtn = app.querySelector("#csv-btn");
  if (csvBtn) csvBtn.addEventListener("click", async () => {
    const errorEl = app.querySelector("#csv-error");
    errorEl.hidden = true;
    try {
      await downloadHistoryCsv();
      showToast("ดาวน์โหลดไฟล์ CSV แล้ว");
    } catch (err) {
      errorEl.textContent = err.message;
      errorEl.hidden = false;
    }
  });
}

// ---------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------
const SATISFACTION_BUCKETS = [
  { value: "0-1", label: "0-1", hint: "ควรปรับปรุง" },
  { value: "2-3", label: "2-3", hint: "พอใช้" },
  { value: "4-5", label: "4-5", hint: "ปานกลาง" },
  { value: "6-8", label: "6-8", hint: "ดี" },
  { value: "9-10", label: "9-10", hint: "ดีมาก" },
];
const SATISFACTION_TRIGGER_COUNT = 3; // โผล่ถามหลังผู้ใช้พิมพ์ครบกี่ข้อความ

function satisfactionCardHtml() {
  return `
    <div class="card satisfaction-card" id="satisfaction-card">
      <p class="satisfaction-title">การพูดคุยนี้ช่วยคุณได้มากแค่ไหน?</p>
      <p class="subtitle" style="margin-bottom:0.9rem">ให้คะแนน 0 (ไม่ช่วยเลย) ถึง 10 (ช่วยได้มากที่สุด)</p>
      <div class="satisfaction-options">
        ${SATISFACTION_BUCKETS.map(
          (b) => `<button type="button" class="satisfaction-pill" data-bucket="${b.value}" title="${b.hint}">${b.label}</button>`
        ).join("")}
      </div>
      <button type="button" class="skip-link" id="satisfaction-skip">ข้ามไปก่อน</button>
    </div>`;
}

async function renderChat() {
  const ob = getOb(); // v38 ครั้งแรก
  // g9 คุยต่อจากหน้า "ประวัติ": เปิดบทสนทนาเดิม (ข้อความเก่าครบ บอทเห็นประวัติเดิม) แทนการเริ่มบทสนทนาใหม่
  const resumeId = !ob && state.params && state.params.conversation_id;
  wrap(`<p class="subtitle">${resumeId ? "กำลังโหลดบทสนทนาเดิม..." : "กำลังเริ่มบทสนทนา..."}</p>`);
  let conversation;
  let messages;
  let resumed = false;
  let resumedRisk = false;
  if (resumeId) {
    try {
      const old = await api("GET", `/chat/conversations/${encodeURIComponent(resumeId)}/messages`);
      conversation = { conversation_id: resumeId };
      messages = old.map((m) => ({ message_id: m.message_id, sender: m.sender, content: m.content }));
      resumedRisk = old.some((m) => m.sentiment_flag === "crisis");
      const last = old.length ? old[old.length - 1].created_at : null;
      messages.push({ message_id: "resume-note", sender: "note", content: `คุยต่อจากครั้งก่อน${last ? ` (${fmtDate(last, { dateStyle: "medium", timeStyle: "short" })})` : ""} ใจดีจำเรื่องที่เล่าไว้ในบทสนทนานี้ได้นะครับ` });
      resumed = true;
    } catch (err) {
      showToast("เปิดบทสนทนาเดิมไม่ได้ เลยเริ่มบทสนทนาใหม่ให้นะครับ", 2500);
    }
  }
  if (!resumed) {
    conversation = await api("POST", "/chat/conversations");
    messages = [{ message_id: "welcome", sender: "ai", content: "สวัสดีครับ ผมพร้อมรับฟังคุณอยู่ตรงนี้ วันนี้อยากเล่าอะไรให้ฟังบ้างไหมครับ?" }];
  }
  let showHotline = !!(ob && ob.risk) || resumedRisk;
  const BUBBLE_DELAY_MS = 500; // หน่วงระหว่างกล่องข้อความของบอท (เดิม 700)
  let sending = false;
  // v70 รอนาน (เช่น โมเดลบนคอมเพิ่งถูกปลุก) -> เปลี่ยนข้อความ "กำลังพิมพ์..." ให้รู้ว่าระบบไม่ได้ค้าง
  const TYPING = "กำลังพิมพ์...";
  const SLOW_STEPS = [[5000, "กำลังคิดคำตอบอยู่ อีกสักครู่นะครับ..."], [15000, "ใช้เวลานานกว่าปกตินิดหน่อย ขอบคุณที่รอนะครับ..."]];
  let typingText = TYPING;
  let slowTimers = [];
  function startSlowTimers() {
    typingText = TYPING;
    slowTimers = SLOW_STEPS.map(([ms, text]) => setTimeout(() => {
      typingText = text;
      const el = app.querySelector("#typing");
      if (el) el.textContent = text;
    }, ms));
  }
  function stopSlowTimers() {
    slowTimers.forEach(clearTimeout);
    slowTimers = [];
    typingText = TYPING;
  }
  let satisfactionPrompted = resumed; // ถามไปแล้วหรือยัง (ถามแค่ครั้งเดียวต่อบทสนทนา) g9 คุยต่อ = ไม่ถามซ้ำ
  let satisfactionResolved = resumed; // ตอบ (หรือกดข้าม) แล้ว ไม่ต้องโชว์การ์ดอีก (g9 คุยต่อ: บทสนทนานี้เคยถามไปแล้ว)
  let satisfactionSubmitting = false;

  // v35 ช่องพิมพ์พร้อมพิมพ์ตลอด: วาดทั้งหน้าครั้งเดียว หลังจากนั้นอัปเดตเฉพาะส่วนที่เปลี่ยน (กล่องข้อความ/แบนเนอร์/การ์ดคะแนน)
  // ไม่สร้างช่องพิมพ์ใหม่ -> เคอร์เซอร์ ข้อความที่พิมพ์ค้างไว้ และคีย์บอร์ดมือถือไม่หาย
  // คอม: โฟกัสตั้งแต่เข้าหน้า / มือถือ: ไม่โฟกัสตอนเข้าหน้า (คีย์บอร์ดจะบังครึ่งจอ) แต่หลังผู้ใช้แตะแล้วจะค้างไว้ตลอด
  const isDesktop = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  let built = false;

  function focusInput() {
    const input = app.querySelector("#chat-input");
    if (!input) return;
    try { input.focus({ preventScroll: true }); } catch { input.focus(); }
  }

  function bubblesHtml() {
    return messages
      .map((m) => m.sender === "note" ? `<div class="chat-note">${escapeHtml(m.content)}</div>` : `<div class="msg ${m.sender === "user" ? "user" : "ai"}">${escapeHtml(m.content)}</div>${actionCardsHtml(m.action_cards)}${m.debug ? `<div class="g9-debug" style="font-size:0.72rem;color:#888;margin:-0.2rem 0 0.6rem 0.4rem">${escapeHtml(m.debug)}</div>` : ""}`)
      .join("") + (sending ? `<div class="msg ai typing" id="typing">${escapeHtml(typingText)}</div>` : "");
  }

  function build() {
    wrap(`
      <h1>แชทบอทรับฟัง</h1>
      <p class="subtitle">พื้นที่ปลอดภัยสำหรับระบายความรู้สึก${ob ? "" : resumed
        ? ` · <a href="#" data-nav="chat" id="chat-new">เริ่มเรื่องใหม่</a>`
        : ` · <a href="#" id="chat-old">คุยเรื่องเดิมต่อ</a>`}</p>
      ${ob ? `<div class="notice-box onboard-chat">
        <p style="margin:0 0 0.6rem">👋 ขั้นสุดท้ายของการเริ่มใช้งาน: ลองเล่าให้ PSYNEST ฟังได้เลย เรื่องเล็กหรือใหญ่ก็ได้ พอพร้อมแล้วกด "จบการคุยและดูผล" เพื่อดูผลประเมินของคุณ</p>
        <button class="btn" type="button" id="onboard-finish">จบการคุยและดูผล</button>
      </div>` : ""}
      <div id="hotline-slot"></div>
      <div class="card">
        <div class="chat-window" id="chat-window"></div>
        <p class="error-text" id="form-error" hidden></p>
        <form class="chat-input-row" id="chat-form">
          <input id="chat-input" placeholder="พิมพ์ข้อความของคุณที่นี่..." autocomplete="off" enterkeyhint="send" />
          <button class="btn" type="submit" id="chat-send">ส่ง</button>
        </form>
      </div>
      <div id="satisfaction-slot"></div>
    `);
    built = true;
    const sendBtn = app.querySelector("#chat-send");
    // กดปุ่มส่งแล้วโฟกัสไม่หลุดจากช่องพิมพ์ (คีย์บอร์ดมือถือไม่หุบ)
    sendBtn.addEventListener("mousedown", (e) => e.preventDefault());
    app.querySelector("#chat-form").addEventListener("submit", onSubmit);
    const oldLink = app.querySelector("#chat-old");
    if (oldLink) oldLink.addEventListener("click", (e) => { e.preventDefault(); navigate("history", { focus: "chat" }); });
    const finishBtn = app.querySelector("#onboard-finish");
    if (finishBtn) finishBtn.addEventListener("click", () => {
      const cur = getOb() || ob;
      const summary = { afterChat: true, risk: !!cur.risk, chatRisk: !!cur.chatRisk, sent: messages.filter((m) => m.sender === "user").length, topics: cur.topics || [] };
      setOb(null); // จบขั้นตอนครั้งแรก -> หลังจากนี้ไปหน้าไหนก็ได้
      navigate("result", { id: cur.assessment_id, ...summary });
    });
    if (isDesktop) focusInput();
  }

  function paint() {
    if (!built) build();
    const showSatisfaction = satisfactionPrompted && !satisfactionResolved;
    const hotlineSlot = app.querySelector("#hotline-slot");
    if (hotlineSlot) hotlineSlot.innerHTML = showHotline ? hotlineBannerHtml() : "";
    const chatWindow = app.querySelector("#chat-window");
    if (chatWindow) {
      chatWindow.innerHTML = bubblesHtml();
      chatWindow.scrollTop = chatWindow.scrollHeight;
    }
    const slot = app.querySelector("#satisfaction-slot");
    if (slot) slot.innerHTML = showSatisfaction ? satisfactionCardHtml() : "";
    const sendBtn = app.querySelector("#chat-send");
    if (sendBtn) sendBtn.disabled = sending;

    if (showSatisfaction) {
      const card = app.querySelector("#satisfaction-card");
      if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });

      app.querySelectorAll(".satisfaction-pill").forEach((btn) =>
        btn.addEventListener("click", async () => {
          if (satisfactionSubmitting) return;
          satisfactionSubmitting = true;
          try {
            await api("POST", `/chat/conversations/${conversation.conversation_id}/satisfaction`, { bucket: btn.dataset.bucket });
          } catch (err) {
            // ให้คะแนนไม่สำเร็จก็ไม่ต้องรบกวนผู้ใช้ต่อ แค่ปิดการ์ดไปเงียบๆ พอ
            console.warn("ส่งคะแนนความพึงพอใจไม่สำเร็จ:", err.message);
          } finally {
            satisfactionSubmitting = false;
            satisfactionResolved = true;
            paint();
            if (isDesktop) focusInput();
          }
        })
      );

      const skipBtn = app.querySelector("#satisfaction-skip");
      if (skipBtn) skipBtn.addEventListener("click", () => {
        satisfactionResolved = true;
        paint();
        if (isDesktop) focusInput();
      });
    }
    // คอมพิวเตอร์: โฟกัสหลังวาดใหม่ทุกครั้ง (มือถือไม่ต้อง เพราะช่องพิมพ์ไม่ถูกสร้างใหม่ โฟกัสค้างอยู่เอง)
    if (isDesktop) focusInput();
  }

  async function onSubmit(e) {
    e.preventDefault();
    const input = app.querySelector("#chat-input");
    const text = input.value.trim();
    if (!text || sending) return;

    input.value = "";
    focusInput(); // ภายใน gesture ของผู้ใช้ -> คีย์บอร์ดมือถือค้างอยู่
    const errorEl0 = app.querySelector("#form-error");
    if (errorEl0) errorEl0.hidden = true;

    messages.push({ message_id: `local-${Date.now()}`, sender: "user", content: text });
    sending = true;
    startSlowTimers();
    paint();

    try {
      const t0 = performance.now();
      let data;
      try {
        data = await api("POST", `/chat/conversations/${conversation.conversation_id}/messages`, { content: text });
      } finally {
        stopSlowTimers();
      }
      console.log(`[jaidee] เซิร์ฟเวอร์ตอบใน ${Math.round(performance.now() - t0)} ms`);
      showHotline = data.show_hotline_banner || !!(ob && ob.risk);
      if (ob) { // v38 ครั้งแรก: จำเรื่องที่คุยถึงและสัญญาณเสี่ยงไว้สรุปในหน้าผล
        const cur = getOb();
        if (cur) {
          const topics = cur.topics || [];
          if (data.topic_title && !topics.includes(data.topic_title)) topics.push(data.topic_title);
          setOb({ ...cur, topics: topics.slice(0, 5), chatRisk: cur.chatRisk || !!data.show_hotline_banner });
        }
      }
      // คำตอบอาจมีหลายกล่อง: ทยอยโผล่ทีละกล่อง (หน่วงสั้นๆ) ให้เหมือนคนพิมพ์ส่งทีละข้อความ
      const aiMessages = data.ai_messages || [data.ai_message];
      // ปุ่ม action cards แสดงใต้กล่องสุดท้ายของคำตอบรอบนี้
      const cards = (data.user_response && data.user_response.action_cards) || [];
      if (cards.length > 0) aiMessages[aiMessages.length - 1] = { ...aiMessages[aiMessages.length - 1], action_cards: cards };
      if (data.debug) aiMessages[aiMessages.length - 1] = { ...aiMessages[aiMessages.length - 1], debug: data.debug }; // g9 G9_DEBUG=1 เท่านั้น
      // v17: กล่องแรกโผล่ทันที กล่องถัดไปหน่วงสั้นลง (500 ms) และแสดง "กำลังพิมพ์..." ระหว่างรอ ไม่ให้ดูเหมือนค้าง
      for (let i = 0; i < aiMessages.length; i++) {
        messages.push(aiMessages[i]);
        sending = i < aiMessages.length - 1; // ยังมีกล่องต่อไป -> โชว์กำลังพิมพ์
        paint();
        if (i < aiMessages.length - 1) {
          await new Promise((resolve) => setTimeout(resolve, BUBBLE_DELAY_MS));
        }
      }

      const sentCount = messages.filter((m) => m.sender === "user").length;
      if (sentCount >= SATISFACTION_TRIGGER_COUNT && !satisfactionPrompted) {
        satisfactionPrompted = true;
      }
    } catch (err) {
      const errorEl = app.querySelector("#form-error");
      if (errorEl) {
        errorEl.textContent = err.message;
        errorEl.hidden = false;
      }
    } finally {
      sending = false;
      paint();
    }
  }

  paint();
}

// ---------------------------------------------------------------------
// v30 สมุดบันทึกความรู้สึก: เลือกอารมณ์ + เขียนอิสระ บอทไม่ตอบ แต่ตรวจวิกฤตทุกครั้ง
// ---------------------------------------------------------------------
const MOODS = [
  { value: 1, emoji: "😢", label: "แย่มาก" },
  { value: 2, emoji: "🙁", label: "ไม่ค่อยดี" },
  { value: 3, emoji: "😐", label: "เฉยๆ" },
  { value: 4, emoji: "🙂", label: "ดี" },
  { value: 5, emoji: "😄", label: "ดีมาก" },
];
const JOURNAL_MAX = 3000;
const moodOf = (v) => MOODS.find((m) => m.value === v) || MOODS[2];

async function renderJournal() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  let entries = await api("GET", "/journal");
  let mood = null;
  let alert = null; // {cards} หลังบันทึกข้อความที่มีความเสี่ยง
  const draft = { text: (state.params && state.params.draft) || "" }; // v31 มาจากแบบฝึก "3 เรื่องดีๆ"

  function paint() {
    const recent = entries.slice(0, 7).reverse();
    wrap(`
      <h1>บันทึกความรู้สึก</h1>
      <p class="subtitle">พื้นที่เขียนระบายของคุณเอง แชทบอทจะไม่ตอบ อ่านย้อนหลังได้ตลอด</p>
      ${alert ? hotlineBannerHtml("สิ่งที่คุณเขียนฟังดูหนักมาก คุณไม่จำเป็นต้องแบกไว้คนเดียว") + `<div style="margin-bottom:1rem">${actionCardsHtml(alert.cards)}</div>` : ""}
      <div class="card">
        <h2>วันนี้รู้สึกยังไง?</h2>
        <div class="mood-row" role="radiogroup" aria-label="อารมณ์ของวันนี้">
          ${MOODS.map((m) => `<button type="button" class="mood-pill ${mood === m.value ? "selected" : ""}" role="radio"
              aria-checked="${mood === m.value}" data-mood="${m.value}"><span class="mood-emoji" aria-hidden="true">${m.emoji}</span>${m.label}</button>`).join("")}
        </div>
        <div class="field" style="margin-top:1rem">
          <label for="journal-text">อยากเล่าอะไรก็เขียนได้เลย (ไม่บังคับ)</label>
          <textarea id="journal-text" rows="6" maxlength="${JOURNAL_MAX}" placeholder="วันนี้เกิดอะไรขึ้นบ้าง รู้สึกยังไง...">${escapeHtml(draft.text)}</textarea>
          <div class="char-count" id="char-count">${draft.text.length}/${JOURNAL_MAX}</div>
        </div>
        <p class="error-text" id="form-error" hidden></p>
        <button class="btn btn-block" id="save-journal" type="button" ${mood ? "" : "disabled"}>บันทึก</button>
        <p class="subtitle" style="font-size:0.82rem;margin:0.7rem 0 0">ถ้าเขียนว่ารู้สึกไม่ปลอดภัย แอปจะแสดงเบอร์สายด่วนให้ทันที แต่ไม่มีใครเฝ้าอ่านแบบทันที
          ${state.research && state.research.research_consent ? " · คุณยินยอมให้เก็บข้อมูลวิจัย ข้อความ (ลบชื่อ เบอร์ โรงเรียนแล้ว) จะถูกเก็บเพื่อวัดผลโครงงาน" : ""}</p>
      </div>

      ${recent.length > 1 ? `<div class="card"><h2>อารมณ์ ${recent.length} ครั้งล่าสุด</h2>
        <div class="mood-strip">${recent.map((e) => `<span title="${fmtDate(e.created_at, { dateStyle: "medium" })}: ${moodOf(e.mood).label}">
          <span class="mood-emoji">${moodOf(e.mood).emoji}</span><small>${new Date(e.created_at).toLocaleDateString("th-TH", { day: "numeric", month: "short" })}</small></span>`).join("")}</div></div>` : ""}

      <div class="card">
        <h2>บันทึกที่ผ่านมา</h2>
        ${entries.length === 0 ? `<div class="empty-state"><p>ยังไม่มีบันทึก ลองเขียนอันแรกดูนะคะ</p></div>`
          : entries.map((e) => `
            <div class="journal-item">
              <div class="journal-meta">
                <span><span class="mood-emoji" aria-hidden="true">${moodOf(e.mood).emoji}</span> ${moodOf(e.mood).label} · ${fmtDate(e.created_at, { dateStyle: "medium", timeStyle: "short" })}</span>
                <button type="button" class="skip-link" data-del="${e.entry_id}">ลบ</button>
              </div>
              ${e.content ? `<p class="journal-text">${escapeHtml(e.content)}</p>` : ""}
            </div>`).join("")}
      </div>
    `);

    const ta = app.querySelector("#journal-text");
    ta.addEventListener("input", () => {
      draft.text = ta.value;
      app.querySelector("#char-count").textContent = `${ta.value.length}/${JOURNAL_MAX}`;
    });
    app.querySelectorAll("[data-mood]").forEach((b) => b.addEventListener("click", () => {
      mood = Number(b.dataset.mood);
      paint();
      app.querySelector("#journal-text").focus();
    }));
    app.querySelector("#save-journal").addEventListener("click", async (e) => {
      const btn = e.target;
      const errorEl = app.querySelector("#form-error");
      errorEl.hidden = true;
      btn.disabled = true;
      btn.textContent = "กำลังบันทึก...";
      try {
        const data = await api("POST", "/journal", { mood, content: draft.text });
        entries = [data.entry].concat(entries);
        alert = data.show_hotline_banner ? { cards: data.action_cards } : null;
        mood = null;
        draft.text = "";
        paint();
        showToast(alert ? "บันทึกแล้ว · ถ้าตอนนี้ไม่ปลอดภัย โทร 1323 ได้เลยนะคะ" : "บันทึกแล้ว 🙏");
        window.scrollTo(0, 0);
      } catch (err) {
        errorEl.textContent = err.message;
        errorEl.hidden = false;
        btn.disabled = false;
        btn.textContent = "บันทึก";
      }
    });
    app.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      if (!window.confirm("ลบบันทึกนี้ใช่ไหม? (ลบแล้วกู้คืนไม่ได้)")) return;
      try {
        await api("DELETE", `/journal/${b.dataset.del}`);
        entries = entries.filter((x) => x.entry_id !== b.dataset.del);
        paint();
      } catch (err) {
        showToast(err.message);
      }
    }));
  }

  paint();
}

// ---------------------------------------------------------------------
// v31 ปฏิทิน + แจ้งเตือน (แบบ ooca): ตั้งเตือน 9Q / บันทึกความรู้สึก แยกกัน
//   เห็นในแอป (กล่องบนหน้าหลัก) + เพิ่มลงปฏิทินมือถือ (.ics หรือ Google Calendar) ให้มือถือเด้งเตือนเอง
// ---------------------------------------------------------------------
const REMINDER_ICON = { assessment: "📋", journal: "📝" };
const APP_URL = () => (location.protocol.startsWith("http") ? location.origin + "/" : "");
const pad2 = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const reminderText = (kind) => kind === "assessment"
  ? { title: "PSYNEST: ทำแบบประเมิน 9Q", desc: "ใช้เวลาประมาณ 2 นาที ทำซ้ำเพื่อดูว่าใจเราเปลี่ยนไปยังไง" }
  : { title: "PSYNEST: เขียนบันทึกความรู้สึก", desc: "เลือกอารมณ์ของวันนี้ แล้วเขียนสั้นๆ สักบรรทัดก็ได้" };

// ครั้งถัดไป + เวลา -> 20261125T190000 (เวลาไทย) เริ่มจากครั้งถัดไป ไม่ให้ปฏิทินมีนัดย้อนหลัง
const firstDate = (s) => (s.next_dates && s.next_dates[0]) || s.start_date;
const icsStamp = (s) => firstDate(s).replace(/-/g, "") + "T" + s.time_of_day.replace(":", "") + "00";
const icsEsc = (t) => String(t).replace(/\\/g, "\\\\").replace(/;/g, "\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");
const rrule = (s) => (s.interval_days % 7 === 0 ? `FREQ=WEEKLY;INTERVAL=${s.interval_days / 7}` : `FREQ=DAILY;INTERVAL=${s.interval_days}`);

function buildIcs(schedules) {
  const now = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+/, "");
  const uidBase = (state.user && state.user.user_id) || "jaidee";
  const events = schedules.filter((s) => s.enabled).map((s) => {
    const t = reminderText(s.kind), url = APP_URL();
    return ["BEGIN:VEVENT", `UID:jaidee-${s.kind}-${uidBase}@jaidee`, `DTSTAMP:${now}`,
      `DTSTART;TZID=Asia/Bangkok:${icsStamp(s)}`, "DURATION:PT10M", `RRULE:${rrule(s)}`,
      `SUMMARY:${icsEsc(t.title)}`, `DESCRIPTION:${icsEsc(t.desc + (url ? "\nเปิดแอป: " + url : ""))}`, ...(url ? [`URL:${url}`] : []),
      "BEGIN:VALARM", "ACTION:DISPLAY", `DESCRIPTION:${icsEsc(t.title)}`, "TRIGGER:PT0M", "END:VALARM", "END:VEVENT"];
  });
  return ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//jaidee//reminders//TH", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
    "BEGIN:VTIMEZONE", "TZID:Asia/Bangkok", "BEGIN:STANDARD", "DTSTART:19700101T000000", "TZOFFSETFROM:+0700", "TZOFFSETTO:+0700",
    "TZNAME:ICT", "END:STANDARD", "END:VTIMEZONE", ...events.flat(), "END:VCALENDAR"].join("\r\n");
}

function googleCalUrl(s) {
  const t = reminderText(s.kind);
  const start = icsStamp(s), [hh, mm] = s.time_of_day.split(":").map(Number);
  const endMin = hh * 60 + mm + 10;
  const end = firstDate(s).replace(/-/g, "") + "T" + pad2(Math.floor(endMin / 60) % 24) + pad2(endMin % 60) + "00";
  const q = new URLSearchParams({ action: "TEMPLATE", text: t.title, dates: `${start}/${end}`, ctz: "Asia/Bangkok",
    details: t.desc + (APP_URL() ? "\nเปิดแอป: " + APP_URL() : ""), recur: `RRULE:${rrule(s)}` });
  return "https://calendar.google.com/calendar/render?" + q.toString();
}

function downloadIcs(schedules) {
  const blob = new Blob([buildIcs(schedules)], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob), a = document.createElement("a");
  a.href = url; a.download = "jaidee-reminders.ics";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const thDate = (iso, opts = { weekday: "short", day: "numeric", month: "short" }) => new Date(iso + "T12:00:00").toLocaleDateString("th-TH", opts);

// ทุกวันที่จะเตือนในช่วง [from, to] (ใช้ระบายในปฏิทิน)
function reminderDatesBetween(s, from, to) {
  const out = [];
  if (!s.enabled) return out;
  const start = new Date(s.start_date + "T12:00:00");
  let k = Math.max(0, Math.ceil((from - start) / 86400000 / s.interval_days));
  for (let d = new Date(start.getTime() + k * s.interval_days * 86400000); d <= to; k++, d = new Date(start.getTime() + k * s.interval_days * 86400000)) out.push(ymd(d));
  return out;
}

async function renderCalendar() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  const [rem, history, journal] = await Promise.all([
    api("GET", "/reminders"), api("GET", "/assessments"), api("GET", "/journal").catch(() => []),
  ]);
  let schedules = rem.schedules;
  const today = new Date();
  let month = new Date(today.getFullYear(), today.getMonth(), 1);
  let savedKind = null;

  function monthGrid() {
    const first = new Date(month), last = new Date(month.getFullYear(), month.getMonth() + 1, 0, 23);
    const byDay = {};
    const add = (d, k, v) => { (byDay[d] = byDay[d] || {})[k] = v; };
    history.forEach((a) => add(ymd(new Date(a.completed_at)), "assess", a));
    journal.slice().reverse().forEach((e) => add(ymd(new Date(e.created_at)), "mood", e.mood)); // ใหม่สุดของวันทับ
    schedules.forEach((s) => reminderDatesBetween(s, first, last).forEach((d) => add(d, "rem_" + s.kind, true)));
    const cells = [];
    for (let i = 0; i < first.getDay(); i++) cells.push(`<div class="cal-cell empty"></div>`);
    for (let day = 1; day <= last.getDate(); day++) {
      const d = ymd(new Date(month.getFullYear(), month.getMonth(), day)), x = byDay[d] || {};
      const isT = d === ymd(today);
      const marks = [
        x.assess ? `<span title="ทำ 9Q: ${x.assess.total_score}/27" class="cal-mark ${x.assess.self_harm_risk_flag ? "risk" : ""}">📋</span>` : "",
        x.mood ? `<span title="บันทึก: ${moodOf(x.mood).label}">${moodOf(x.mood).emoji}</span>` : "",
        x.rem_assessment && !x.assess ? `<span class="cal-rem" title="วันเตือนทำ 9Q">🔔</span>` : "",
        x.rem_journal && !x.mood ? `<span class="cal-rem" title="วันเตือนเขียนบันทึก">✏️</span>` : "",
      ].join("");
      cells.push(`<div class="cal-cell ${isT ? "today" : ""}" aria-label="${thDate(d, { day: "numeric", month: "long" })}"><span class="cal-day">${day}</span><span class="cal-marks">${marks}</span></div>`);
    }
    return cells.join("");
  }

  function scheduleCard(s) {
    return `<div class="reminder-row" data-kind="${s.kind}">
        <div class="reminder-head">
          <strong>${REMINDER_ICON[s.kind]} เตือน${escapeHtml(s.label)}</strong>
          <label class="switch"><input type="checkbox" name="enabled" ${s.enabled ? "checked" : ""} /><span>${s.enabled ? "เปิด" : "ปิด"}</span></label>
        </div>
        <div class="reminder-fields" ${s.enabled ? "" : "hidden"}>
          <div class="field"><label>ความถี่</label><select name="interval_days">
            ${s.interval_options.map((o) => `<option value="${o.days}" ${o.days === s.interval_days ? "selected" : ""}>${o.label}</option>`).join("")}</select></div>
          <div class="field"><label>เริ่มวันที่</label><input type="date" name="start_date" value="${s.start_date}" /></div>
          <div class="field"><label>เวลา</label><input type="time" name="time_of_day" value="${s.time_of_day}" /></div>
        </div>
        <p class="subtitle reminder-next">${s.enabled && s.next_dates.length
          ? `ครั้งถัดไป: ${s.next_dates.map((d) => thDate(d)).join(" · ")} เวลา ${s.time_of_day} น.` : "ปิดการแจ้งเตือนเรื่องนี้อยู่"}
          ${savedKind === s.kind ? ` <span class="saved-ok">บันทึกแล้ว ✓</span>` : ""}</p>
        <p class="error-text" data-err hidden></p>
      </div>`;
  }

  function paint() {
    const enabled = schedules.filter((s) => s.enabled);
    wrap(`
      <h1>ปฏิทินและการแจ้งเตือน</h1>
      <p class="subtitle">ตั้งให้แอปชวนทำแบบประเมินและเขียนบันทึกเป็นประจำ แล้วดูย้อนหลังได้ว่าทำวันไหนบ้าง</p>

      <div class="card">
        <h2>การแจ้งเตือน</h2>
        ${schedules.map(scheduleCard).join("")}
      </div>

      <div class="card">
        <h2>ให้มือถือเตือนด้วย</h2>
        <p class="subtitle" style="margin-top:0">การแจ้งเตือนในแอปจะเห็นตอนเปิดแอปเท่านั้น ถ้าอยากให้มือถือเด้งเตือนแม้ไม่ได้เปิดแอป ให้เพิ่มลงปฏิทินของมือถือ (ทำครั้งเดียว ถ้าเปลี่ยนวันหรือเวลา ให้เพิ่มใหม่อีกครั้ง)</p>
        ${enabled.length === 0 ? `<p class="subtitle">เปิดการแจ้งเตือนอย่างน้อย 1 เรื่องก่อนนะคะ</p>` : `
        <div class="cal-export">
          <button class="btn" type="button" id="ics-btn">📅 เพิ่มลงปฏิทินมือถือ</button>
          ${enabled.map((s) => `<a class="btn btn-secondary" target="_blank" rel="noopener" href="${googleCalUrl(s)}">Google Calendar: ${escapeHtml(s.label)}</a>`).join("")}
        </div>
        <p class="subtitle" style="font-size:0.82rem">iPhone: กดปุ่มแรก แล้วเลือก "เพิ่มทั้งหมด" · Android: ใช้ปุ่ม Google Calendar ทีละเรื่องแล้วกด "บันทึก"</p>`}
      </div>

      <div class="card">
        <div class="card-head">
          <button class="btn btn-secondary cal-nav" type="button" data-m="-1" aria-label="เดือนก่อน">‹</button>
          <h2 style="margin:0">${month.toLocaleDateString("th-TH", { month: "long", year: "numeric" })}</h2>
          <button class="btn btn-secondary cal-nav" type="button" data-m="1" aria-label="เดือนถัดไป">›</button>
        </div>
        <div class="cal-grid cal-week">${["อา", "จ", "อ", "พ", "พฤ", "ศ", "ส"].map((d) => `<div>${d}</div>`).join("")}</div>
        <div class="cal-grid">${monthGrid()}</div>
        <p class="subtitle cal-legend">📋 ทำ 9Q แล้ว (สีแดง = ข้อ 9 มีความเสี่ยง) · 😐 อารมณ์ในบันทึก · 🔔 วันเตือนทำ 9Q · ✏️ วันเตือนเขียนบันทึก</p>
      </div>
    `);

    app.querySelectorAll(".cal-nav").forEach((b) => b.addEventListener("click", () => {
      month = new Date(month.getFullYear(), month.getMonth() + Number(b.dataset.m), 1);
      paint();
    }));
    const ics = app.querySelector("#ics-btn");
    if (ics) ics.addEventListener("click", () => { downloadIcs(schedules); showToast("ดาวน์โหลดไฟล์ปฏิทินแล้ว เปิดไฟล์เพื่อเพิ่มลงปฏิทิน"); });
    app.querySelectorAll(".reminder-row").forEach((rowEl) => {
      const kind = rowEl.dataset.kind;
      rowEl.querySelectorAll("input, select").forEach((inp) => inp.addEventListener("change", async () => {
        const get = (n) => rowEl.querySelector(`[name="${n}"]`);
        const errEl = rowEl.querySelector("[data-err]");
        errEl.hidden = true;
        try {
          const res = await api("PUT", `/reminders/${kind}`, {
            enabled: get("enabled").checked, interval_days: Number(get("interval_days").value),
            start_date: get("start_date").value, time_of_day: get("time_of_day").value,
          });
          schedules = res.schedules;
          savedKind = kind;
          paint();
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        }
      }));
    });
  }
  paint();
}

// ---------------------------------------------------------------------
// v31 คลังแบบฝึกดูแลใจ (แบบ ooca): ฝึกได้เองในแอป ไม่เก็บสิ่งที่พิมพ์
// ---------------------------------------------------------------------
const EXERCISES = [
  { id: "breathe", icon: "🌬️", title: "หายใจช้าๆ 4-2-6", time: "1-3 นาที", text: "มีวงกลมช่วยจับจังหวะ ช่วยให้ใจเย็นลงเวลาตื่นเต้นหรือกังวล" },
  { id: "ground", icon: "🖐️", title: "5-4-3-2-1 กลับมาอยู่กับตอนนี้", time: "3 นาที", text: "ใช้ประสาทสัมผัสดึงใจกลับมา เวลาคิดวนหรือใจลอยไปไกล" },
  { id: "muscle", icon: "💪", title: "คลายกล้ามเนื้อทีละส่วน", time: "4 นาที", text: "เกร็งแล้วคลาย ช่วยให้รู้ตัวว่าตรงไหนตึง เหมาะก่อนนอน" },
  { id: "good3", icon: "🌟", title: "3 เรื่องดีๆ วันนี้", time: "3 นาที", text: "เขียนเรื่องเล็กๆ ที่ทำให้ยิ้มได้ แล้วเก็บลงบันทึกความรู้สึก" },
];
const ARTICLES = [
  { icon: "😴", title: "นอนไม่ค่อยหลับ ลองแบบนี้", points: [
    "เข้านอนและตื่นเวลาเดิมทุกวัน รวมวันหยุดด้วย",
    "เลิกเล่นมือถือก่อนนอนสัก 30 นาที แสงจอทำให้สมองยังตื่นอยู่",
    "เลี่ยงกาแฟ ชาเย็น น้ำอัดลม หลังบ่ายสอง",
    "นอนไม่หลับเกิน 20 นาที ลุกไปทำอะไรเบาๆ ในที่แสงสลัว แล้วค่อยกลับมานอน",
    "ถ้านอนไม่หลับติดต่อกันหลายสัปดาห์จนกระทบการเรียน ลองปรึกษาแพทย์" ] },
  { icon: "📚", title: "เครียดเรื่องเรียนและสอบ", points: [
    "แบ่งงานใหญ่เป็นชิ้นเล็กๆ เริ่มจากชิ้นที่ใช้เวลาไม่เกิน 10 นาที",
    "อ่าน 25 นาที พัก 5 นาที (เทคนิคโพโมโดโร) แล้วลุกขยับตัวตอนพัก",
    "เทียบกับตัวเองเมื่อวาน ไม่ต้องเทียบกับเพื่อน",
    "บอกครูหรือผู้ปกครองตรงๆ ถ้างานเยอะจนทำไม่ทัน ขอเลื่อนหรือขอคำแนะนำได้",
    "นอนให้พอ สมองจำสิ่งที่อ่านได้ดีขึ้นตอนเรานอนหลับ" ] },
  { icon: "🤝", title: "เมื่อไหร่ควรขอความช่วยเหลือ", points: [
    "รู้สึกเศร้า เบื่อ หรือไม่มีความสุขเกือบทุกวัน นานเกิน 2 สัปดาห์",
    "การนอน การกิน การเรียน หรือความสัมพันธ์เปลี่ยนไปมาก",
    "ผล 9Q อยู่ระดับปานกลางขึ้นไป หรือข้อ 9 มีความเสี่ยง",
    "เริ่มด้วยการเล่าให้คนที่ไว้ใจฟัง ครูแนะแนว หรือห้องพยาบาลของโรงเรียน",
    "มีความคิดทำร้ายตัวเอง โทร 1323 ได้ทันที ตลอด 24 ชั่วโมง ฟรี หรือ 1669 ถ้าฉุกเฉิน" ] },
];
let exerciseTimer = null;
const stopExerciseTimer = () => { if (exerciseTimer) { clearInterval(exerciseTimer); clearTimeout(exerciseTimer); exerciseTimer = null; } };
const reducedMotion = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function renderExercises() {
  stopExerciseTimer();
  const open = state.params && state.params.exercise;
  if (open) return renderExercise(open);
  wrap(`
    <h1>ฝึกดูแลใจ</h1>
    <p class="subtitle">แบบฝึกสั้นๆ ทำได้เองทุกที่ ไม่มีถูกผิด ถ้าทำแล้วไม่สบายใจ หยุดได้ทันที</p>
    <div class="exercise-grid">
      ${EXERCISES.map((x) => `<a href="#" class="exercise-card" data-ex="${x.id}">
          <span class="ex-icon" aria-hidden="true">${x.icon}</span>
          <span class="ex-body"><strong>${x.title}</strong><span>${x.text}</span><small>⏱ ${x.time}</small></span></a>`).join("")}
    </div>
    <h2>อ่านสั้นๆ</h2>
    ${ARTICLES.map((a) => `<details class="card article"><summary><span aria-hidden="true">${a.icon}</span> ${a.title}</summary>
        <ul>${a.points.map((p) => `<li>${escapeHtml(p)}</li>`).join("")}</ul></details>`).join("")}
    <p class="subtitle" style="font-size:0.82rem">แบบฝึกเหล่านี้ช่วยดูแลใจเบื้องต้น ไม่ได้แทนการรักษา ถ้ารู้สึกไม่ปลอดภัย โทร 1323 ได้ตลอด 24 ชั่วโมง</p>
  `);
  app.querySelectorAll("[data-ex]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); navigate("exercises", { exercise: a.dataset.ex }); }));
}

function exerciseShell(x, inner) {
  wrap(`
    <a href="#" class="back-link" data-nav="exercises">‹ แบบฝึกทั้งหมด</a>
    <h1>${x.icon} ${x.title}</h1>
    <div class="card exercise-player">${inner}</div>
    <p class="subtitle" style="font-size:0.82rem">ถ้ารู้สึกไม่ปลอดภัย โทร 1323 ได้ตลอด 24 ชั่วโมง ฟรี</p>`);
}

function exerciseDone(x, msg) {
  stopExerciseTimer();
  exerciseShell(x, `<div class="ex-done"><div class="tour-icon">🌿</div><h2>เก่งมากเลย</h2><p>${msg}</p>
    <div class="ex-actions"><a class="btn btn-secondary" href="#" data-nav="exercises">ดูแบบฝึกอื่น</a>
    <a class="btn" href="#" data-nav="journal">เขียนบันทึกความรู้สึก</a></div></div>`);
}

function renderExercise(id) {
  const x = EXERCISES.find((e) => e.id === id);
  if (!x) return navigate("exercises");
  if (id === "breathe") return breatheExercise(x);
  if (id === "good3") return goodThingsExercise(x);
  const steps = id === "ground" ? [
    ["👀", "มองรอบตัว หาสิ่งที่เห็น 5 อย่าง", "ค่อยๆ ไล่สายตา บอกชื่อในใจทีละอย่าง เช่น โต๊ะ หน้าต่าง ต้นไม้"],
    ["✋", "สัมผัส 4 อย่าง", "รู้สึกถึงเท้าที่แตะพื้น เสื้อที่ใส่ มือที่วางอยู่ ลมที่ผ่านผิว"],
    ["👂", "ฟังเสียง 3 อย่าง", "เสียงไกลๆ เสียงใกล้ตัว หรือเสียงลมหายใจของตัวเอง"],
    ["👃", "ได้กลิ่น 2 อย่าง", "ถ้าไม่ได้กลิ่นอะไร นึกถึงกลิ่นที่ชอบ 2 อย่างแทนก็ได้"],
    ["💬", "บอกสิ่งดีๆ กับตัวเอง 1 อย่าง", "เช่น \"ตอนนี้ฉันปลอดภัย\" หรือ \"ฉันกำลังพยายามดูแลตัวเองอยู่\""],
  ] : [
    ["✊", "มือ", "กำมือแน่นๆ"], ["💪", "แขน", "งอแขน เกร็งกล้ามแขน"], ["🤷", "ไหล่", "ยกไหล่ขึ้นชิดหู"],
    ["😬", "ใบหน้า", "หลับตาแน่น ย่นหน้า"], ["🫁", "ท้อง", "แขม่วท้องเกร็งไว้"], ["🦵", "ขาและเท้า", "เหยียดขา จิกปลายเท้า"],
  ];
  let i = 0;
  const muscle = id === "muscle";
  function step() {
    stopExerciseTimer();
    const [ic, title, hint] = steps[i], last = i === steps.length - 1;
    exerciseShell(x, `
      <div class="ex-progress">${steps.map((_, k) => `<span class="${k <= i ? "on" : ""}"></span>`).join("")}</div>
      <div class="ex-step-icon" aria-hidden="true">${ic}</div>
      <h2>${muscle ? "ส่วนที่ " + (i + 1) + ": " : ""}${title}</h2>
      <p class="ex-hint">${hint}</p>
      ${muscle ? `<p class="ex-phase" id="ex-phase" aria-live="polite">เตรียมตัว...</p>` : ""}
      <div class="ex-actions">
        ${i > 0 ? `<button class="btn btn-secondary" type="button" data-s="back">ย้อนกลับ</button>` : ""}
        <button class="btn" type="button" data-s="next">${last ? "เสร็จแล้ว" : "ถัดไป"}</button>
      </div>`);
    app.querySelector('[data-s="next"]').addEventListener("click", () => {
      if (last) exerciseDone(x, muscle ? "ลองสังเกตว่าร่างกายตอนนี้ต่างจากตอนเริ่มไหม ส่วนไหนคลายลงบ้าง" : "ใจกลับมาอยู่กับตอนนี้แล้ว ทำซ้ำได้ทุกครั้งที่คิดวนหรือกังวล");
      else { i++; step(); }
    });
    const back = app.querySelector('[data-s="back"]');
    if (back) back.addEventListener("click", () => { i--; step(); });
    if (muscle) { // เกร็ง 5 วิ -> คลาย 10 วิ -> ไปส่วนถัดไปเอง
      let t = 0;
      const ph = () => app.querySelector("#ex-phase");
      exerciseTimer = setInterval(() => {
        t++;
        const el = ph(); if (!el) return stopExerciseTimer();
        if (t <= 2) el.textContent = "เตรียมตัว...";
        else if (t <= 7) el.textContent = `เกร็งค้างไว้... ${8 - t}`;
        else if (t <= 17) el.textContent = `ปล่อยคลาย หายใจออกช้าๆ... ${18 - t}`;
        else { stopExerciseTimer(); el.textContent = "ดีมาก กด \"ถัดไป\" ได้เลย"; }
      }, 1000);
    }
  }
  step();
}

function breatheExercise(x) {
  const PHASES = [["หายใจเข้า", 4, "in"], ["ค้างไว้", 2, "hold"], ["ผ่อนออกช้าๆ", 6, "out"]];
  let minutes = 1;
  function setup() {
    stopExerciseTimer();
    exerciseShell(x, `
      <p class="ex-hint">นั่งสบายๆ หายใจเข้าทางจมูก 4 วินาที ค้าง 2 วินาที ผ่อนออกทางปาก 6 วินาที หายใจออกยาวกว่าเข้าช่วยให้ร่างกายผ่อนคลาย</p>
      <div class="field"><label>ทำนานเท่าไหร่</label>
        <div class="ex-choice">${[1, 2, 3].map((m) => `<button type="button" class="mood-pill ${m === minutes ? "selected" : ""}" data-min="${m}">${m} นาที</button>`).join("")}</div></div>
      <div class="ex-actions"><button class="btn" type="button" id="ex-start">เริ่ม</button></div>`);
    app.querySelectorAll("[data-min]").forEach((b) => b.addEventListener("click", () => { minutes = Number(b.dataset.min); setup(); }));
    app.querySelector("#ex-start").addEventListener("click", run);
  }
  function run() {
    const end = Date.now() + minutes * 60000;
    let p = 0, left = PHASES[0][1];
    exerciseShell(x, `
      <div class="breath-wrap"><div class="breath-circle" id="breath"></div></div>
      <p class="ex-phase" id="ex-phase" aria-live="polite"></p>
      <p class="ex-hint" id="ex-left"></p>
      <div class="ex-actions"><button class="btn btn-secondary" type="button" id="ex-stop">หยุด</button></div>`);
    app.querySelector("#ex-stop").addEventListener("click", () => exerciseDone(x, "แค่หยุดหายใจช้าๆ สักครู่ก็เป็นการดูแลตัวเองแล้ว"));
    const show = () => {
      const el = app.querySelector("#ex-phase"), c = app.querySelector("#breath"), l = app.querySelector("#ex-left");
      if (!el) return stopExerciseTimer();
      const [name, secs, cls] = PHASES[p];
      el.textContent = `${name} ${left}`;
      if (left === secs) { c.className = "breath-circle " + cls; c.style.transitionDuration = reducedMotion() ? "0s" : secs + "s"; }
      l.textContent = `เหลืออีกประมาณ ${Math.max(0, Math.ceil((end - Date.now()) / 1000))} วินาที`;
    };
    show();
    exerciseTimer = setInterval(() => {
      left--;
      if (left === 0) {
        p = (p + 1) % PHASES.length;
        left = PHASES[p][1];
        if (p === 0 && Date.now() >= end) return exerciseDone(x, "ลองสังเกตลมหายใจและไหล่ของตัวเองตอนนี้ ค่อยๆ ใช้ชีวิตต่อด้วยจังหวะสบายๆ นะคะ");
      }
      show();
    }, 1000);
  }
  setup();
}

function goodThingsExercise(x) {
  exerciseShell(x, `
    <p class="ex-hint">เรื่องเล็กแค่ไหนก็ได้ เช่น ข้าวเที่ยงอร่อย เพื่อนทักมา ทำการบ้านเสร็จ แล้วลองคิดว่าเพราะอะไรเรื่องนั้นถึงเกิดขึ้น</p>
    ${[1, 2, 3].map((n) => `<div class="field"><label for="g${n}">เรื่องที่ ${n}</label><input id="g${n}" maxlength="200" autocomplete="off" /></div>`).join("")}
    <div class="ex-actions"><button class="btn" type="button" id="ex-save">เก็บลงบันทึกความรู้สึก</button></div>
    <p class="subtitle" style="font-size:0.82rem">ข้อความจะไปอยู่ในหน้าบันทึกให้เลือกอารมณ์ก่อนกดบันทึก ถ้ายังไม่กดบันทึกจะไม่ถูกเก็บ</p>`);
  app.querySelector("#ex-save").addEventListener("click", () => {
    const items = [1, 2, 3].map((n) => app.querySelector("#g" + n).value.trim()).filter(Boolean);
    if (!items.length) { showToast("ลองเขียนสักเรื่องก่อนนะคะ"); return; }
    navigate("journal", { draft: "3 เรื่องดีๆ วันนี้\n" + items.map((t, k) => `${k + 1}. ${t}`).join("\n") });
  });
}

// ---------------------------------------------------------------------
// v30 ทัวร์แนะนำการใช้งาน: โผล่ครั้งแรกหลังเข้าหน้าหลัก ดูซ้ำได้จากปุ่ม "❔ คู่มือ" บนเมนู
// ---------------------------------------------------------------------
const TOUR_STEPS = [
  { icon: "👋", title: "ยินดีต้อนรับสู่ PSYNEST", text: "PSYNEST เป็นเพื่อนช่วยดูแลใจ ใช้ได้ทุกวัน เราจะพาดูสั้นๆ ว่าในแอปมีอะไรบ้าง (6 ขั้น กดข้ามได้)" },
  { icon: "📋", title: "แบบประเมิน 9Q", text: "9 ข้อ ใช้เวลาประมาณ 2 นาที ช่วยบอกว่าตอนนี้ใจเราอยู่ระดับไหน ผลทุกครั้งดูย้อนหลังเป็นกราฟได้ที่เมนู \"ประวัติ\" และดาวน์โหลดเป็นไฟล์ได้" },
  { icon: "💬", title: "แชทบอทรับฟัง", text: "อยากระบายหรืออยากได้คำแนะนำ พิมพ์คุยได้เลย บอทจะฟังและถามก่อน ถ้าอยากได้แนวทางให้พิมพ์ว่า \"ควรทำยังไงดี\"" },
  { icon: "📝", title: "บันทึกความรู้สึก", text: "เลือกอารมณ์ของวันนี้แล้วเขียนสั้นๆ ไว้อ่านเอง บอทไม่ตอบ ทำทุกวันจะเห็นว่าอารมณ์เราเปลี่ยนไปยังไง" },
  { icon: "📅", title: "ปฏิทินเตือน + ฝึกดูแลใจ", text: "หน้า \"ปฏิทิน\" ตั้งให้แอปเตือนทำ 9Q และเขียนบันทึก (เริ่มต้นทุก 2 สัปดาห์) และเพิ่มลงปฏิทินมือถือให้เด้งเตือนได้ ส่วนหน้า \"ฝึกใจ\" มีแบบฝึกหายใจ ผ่อนคลาย และบทความสั้นๆ" },
  { icon: "☎️", title: "ถ้ารู้สึกไม่ปลอดภัย", text: "โทรสายด่วนสุขภาพจิต 1323 ได้ตลอด 24 ชั่วโมง ฟรี หรือ 1669 กรณีฉุกเฉิน ถ้าแอปเห็นข้อความที่น่าเป็นห่วงจะแสดงปุ่มโทรให้ทันที\n\nหน้าหลักมีกล่อง \"วันนี้ทำอะไรต่อดี\" คอยบอกขั้นต่อไป และกดปุ่ม ❔ คู่มือ บนเมนูเพื่อดูหน้านี้อีกครั้งได้" },
];

function tourKey() {
  return `jaidee_tour_done_${(state.user && state.user.user_id) || "guest"}`;
}

function maybeStartTour() {
  let done = false;
  try { done = localStorage.getItem(tourKey()) === "1"; } catch (e) { done = true; }
  if (!done) startTour();
}

function startTour() {
  if (document.querySelector(".tour-overlay")) return;
  let i = 0;
  const overlay = document.createElement("div");
  overlay.className = "tour-overlay";
  document.body.appendChild(overlay);
  const close = () => {
    try { localStorage.setItem(tourKey(), "1"); } catch (e) { /* ใช้ต่อได้ แค่จะโผล่อีกครั้ง */ }
    document.removeEventListener("keydown", onKey);
    overlay.remove();
  };
  const onKey = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "ArrowRight" && i < TOUR_STEPS.length - 1) { i++; paint(); }
    if (e.key === "ArrowLeft" && i > 0) { i--; paint(); }
  };
  document.addEventListener("keydown", onKey);

  function paint() {
    const st = TOUR_STEPS[i], last = i === TOUR_STEPS.length - 1;
    overlay.innerHTML = `
      <div class="tour-card" role="dialog" aria-modal="true" aria-labelledby="tour-title">
        <div class="tour-icon" aria-hidden="true">${st.icon}</div>
        <h2 id="tour-title">${escapeHtml(st.title)}</h2>
        <p class="tour-text">${escapeHtml(st.text)}</p>
        <div class="tour-dots" aria-label="ขั้นที่ ${i + 1} จาก ${TOUR_STEPS.length}">
          ${TOUR_STEPS.map((_, k) => `<span class="${k === i ? "on" : ""}"></span>`).join("")}
        </div>
        <div class="tour-actions">
          ${last ? "" : `<button type="button" class="skip-link" data-t="skip">ข้าม</button>`}
          <span style="flex:1"></span>
          ${i > 0 ? `<button type="button" class="btn btn-secondary" data-t="back">ย้อนกลับ</button>` : ""}
          <button type="button" class="btn" data-t="next">${last ? "เริ่มใช้งาน" : "ถัดไป"}</button>
        </div>
      </div>`;
    overlay.querySelector('[data-t="next"]').addEventListener("click", () => { if (last) close(); else { i++; paint(); } });
    const back = overlay.querySelector('[data-t="back"]');
    if (back) back.addEventListener("click", () => { i--; paint(); });
    const skip = overlay.querySelector('[data-t="skip"]');
    if (skip) skip.addEventListener("click", close);
    overlay.querySelector('[data-t="next"]').focus();
  }
  paint();
}

// ---------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------
async function renderSettings() {
  wrap(`<p class="subtitle">กำลังโหลด...</p>`);
  const [research, me] = await Promise.all([api("GET", "/research/consent").catch(() => null), api("GET", "/users/me").catch(() => null)]);

  // v31 การแจ้งเตือนย้ายไปหน้าปฏิทิน (ตั้งแยก 9Q / บันทึก ได้ทุก 1 วัน - 4 สัปดาห์ และเพิ่มลงปฏิทินมือถือได้)
  wrap(`
    <h1>ตั้งค่า</h1>
    <div class="card">
      <h2>การแจ้งเตือน</h2>
      <p class="subtitle" style="margin-top:0">ตั้งให้แอปเตือนทำแบบประเมิน 9Q และเขียนบันทึกความรู้สึก (เริ่มต้นทุก 2 สัปดาห์) และเพิ่มลงปฏิทินมือถือได้ที่หน้าปฏิทิน</p>
      <a class="btn" href="#" data-nav="calendar">📅 ไปหน้าปฏิทินและการแจ้งเตือน</a>
    </div>
    <h2>บัญชี</h2>
    <div class="card">
      <a class="btn btn-secondary" href="#" data-nav="changepw">🔑 เปลี่ยนรหัสผ่าน</a>
    </div>
    <div class="card" id="recovery-card">
      <h2 style="margin-top:0">รหัสกู้คืน</h2>
      <p class="subtitle" style="margin-top:0">${me && me.has_recovery_code ? "มีรหัสกู้คืนแล้ว ถ้าทำหายหรือไม่แน่ใจว่าเก็บไว้ที่ไหน สร้างชุดใหม่ได้ (ชุดเดิมจะใช้ไม่ได้)"
        : "<strong>บัญชีนี้ยังไม่มีรหัสกู้คืน</strong> สร้างไว้เพื่อให้ตั้งรหัสผ่านใหม่เองได้ตอนลืมรหัสผ่าน"}</p>
      <form id="recovery-form">
        <div class="field"><label for="recovery-pw">รหัสผ่านปัจจุบัน</label><input id="recovery-pw" type="password" required autocomplete="current-password" /></div>
        <p class="error-text" id="recovery-error" hidden></p>
        <button class="btn btn-secondary" type="submit">🔐 สร้างรหัสกู้คืนชุดใหม่</button>
      </form>
      <div id="recovery-out" hidden></div>
    </div>
    ${state.research && state.research.demo ? "" : `<h2>ความยินยอมให้เก็บข้อมูล</h2>
    <div class="card">
      <p class="subtitle" style="margin-top:0">ตอนนี้คุณ<strong>ยินยอม</strong>ให้เก็บข้อความแชทและผลประเมิน (ลบข้อมูลที่ระบุตัวตนออกแล้ว) เพื่อวัดผลโครงงาน การใช้งานแอปต้องให้ความยินยอมไว้</p>
      <button class="btn btn-secondary" id="research-withdraw" type="button">ถอนความยินยอม</button>
      <div id="withdraw-confirm" hidden>
        <p style="margin:0.8rem 0 0.6rem">ถอนแล้ว ระบบจะหยุดเก็บข้อมูลทันทีและออกจากระบบ ถ้าอยากกลับมาใช้อีก ต้องกดยินยอมใหม่ ยืนยันไหมครับ?</p>
        <button class="btn" id="withdraw-yes" type="button">ยืนยัน ถอนความยินยอม</button>
        <button class="btn btn-secondary" id="withdraw-no" type="button">ยกเลิก</button>
      </div>
      <p class="subtitle" style="font-size:0.82rem">ถ้าอยากให้ลบข้อมูลที่เก็บไปแล้ว ใช้ "ลบบัญชีและข้อมูลของฉัน" ด้านล่าง</p>
    </div>`}
    <h2>ลบบัญชี</h2>
    <div class="card danger-card">
      <p class="subtitle" style="margin-top:0">ลบบัญชีและข้อมูลทั้งหมดของคุณออกจากระบบถาวร: ผลแบบประเมิน ประวัติแชต บันทึกความรู้สึก ปฏิทิน
        <strong>กู้คืนไม่ได้</strong> ถ้าอยากเก็บผลประเมินไว้ ดาวน์โหลดได้ที่หน้า "ประวัติ" ก่อน</p>
      <button class="btn btn-danger-outline" id="delete-open" type="button">🗑️ ลบบัญชีและข้อมูลของฉัน</button>
      <form id="delete-form" hidden>
        <label class="checkbox-row" style="display:flex;gap:0.5rem;align-items:flex-start;margin:0.9rem 0">
          <input type="checkbox" id="delete-research" checked />
          <span>ลบข้อมูลที่เคยเก็บเพื่อวัดผลโครงงานด้วย (ข้อมูลที่ลบชื่อและอีเมลออกแล้ว)</span>
        </label>
        <div class="field"><label for="delete-pw">รหัสผ่านปัจจุบัน</label><input id="delete-pw" type="password" required autocomplete="current-password" /></div>
        <div class="field"><label for="delete-confirm">พิมพ์คำว่า <strong>ลบบัญชี</strong> เพื่อยืนยัน</label><input id="delete-confirm" required autocomplete="off" /></div>
        <p class="error-text" id="delete-error" hidden></p>
        <button class="btn btn-danger" type="submit">ยืนยัน ลบถาวร</button>
        <button class="btn btn-secondary" id="delete-cancel" type="button">ยกเลิก</button>
      </form>
    </div>
  `);
  // v68 ลบบัญชีและข้อมูลของตัวเอง
  const delForm = app.querySelector("#delete-form");
  app.querySelector("#delete-open").addEventListener("click", (e) => { delForm.hidden = false; e.target.hidden = true; app.querySelector("#delete-pw").focus(); });
  app.querySelector("#delete-cancel").addEventListener("click", () => { delForm.hidden = true; app.querySelector("#delete-open").hidden = false; });
  delForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = app.querySelector("#delete-error"), btn = e.target.querySelector("button[type=submit]");
    err.hidden = true;
    if (app.querySelector("#delete-confirm").value.trim() !== "ลบบัญชี") { err.textContent = 'พิมพ์คำว่า "ลบบัญชี" ให้ถูกต้อง'; err.hidden = false; return; }
    btn.disabled = true; btn.textContent = "กำลังลบ...";
    try {
      const data = await api("POST", "/users/me/delete", { password: app.querySelector("#delete-pw").value,
        confirm: app.querySelector("#delete-confirm").value.trim(), delete_research: app.querySelector("#delete-research").checked });
      const uid = state.user && state.user.user_id;
      try {
        if (uid) localStorage.removeItem("onboarding:" + uid);
        localStorage.removeItem("research_choice");
      } catch (ex) { /* ignore */ }
      state.research = null;
      showToast(data.message, 5000);
      logout();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; btn.textContent = "ยืนยัน ลบถาวร"; }
  });
  // v64 สร้างรหัสกู้คืนชุดใหม่
  app.querySelector("#recovery-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = app.querySelector("#recovery-error"), out = app.querySelector("#recovery-out");
    err.hidden = true;
    try {
      const data = await api("POST", "/auth/recovery-code", { current_password: app.querySelector("#recovery-pw").value });
      e.target.hidden = true;
      out.innerHTML = recoveryCodeHtml(data.recovery_code); out.hidden = false;
      bindRecoveryButtons(data.recovery_code, state.user && state.user.email);
      if (state.user) setAuth(state.token, { ...state.user, has_recovery_code: true });
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  // v37 ถอนความยินยอม = หยุดเก็บข้อมูลทันที + ออกจากระบบ (บัญชียังอยู่ กลับมายินยอมใหม่ได้)
  const box = app.querySelector("#withdraw-confirm");
  if (!box) return; // เวอร์ชันทดลอง
  app.querySelector("#research-withdraw").addEventListener("click", () => { box.hidden = false; app.querySelector("#withdraw-yes").focus(); });
  app.querySelector("#withdraw-no").addEventListener("click", () => { box.hidden = true; });
  app.querySelector("#withdraw-yes").addEventListener("click", async (e) => {
    e.target.disabled = true;
    const choice = { research_consent: false, age_band: research ? research.age_band : null, guardian_ack: false };
    try { await api("PUT", "/research/consent", choice); }
    catch (err) { e.target.disabled = false; showToast("ถอนไม่สำเร็จ ลองใหม่อีกครั้ง", 2000); return; }
    state.research = null;
    try { localStorage.removeItem("research_choice"); } catch (ex) { /* ignore */ }
    showToast("ถอนความยินยอมแล้ว ระบบหยุดเก็บข้อมูลและออกจากระบบแล้ว", 2500);
    logout();
  });
}

// ---------------------------------------------------------------------
// เริ่มแอป
// ---------------------------------------------------------------------
// v37 เปิดจากลิงก์ตั้งรหัสใหม่ในอีเมล (?reset=...) แล้วลบ token ออกจากแถบที่อยู่ทันที
(() => {
  const t = new URLSearchParams(location.search).get("reset");
  if (t && /^[A-Za-z0-9_-]{20,100}$/.test(t)) {
    state.resetToken = t;
    try { history.replaceState(null, "", location.pathname); } catch (e) { /* ignore */ }
    navigate("reset", { token: t });
  } else navigate(state.token ? "dashboard" : "login");
})();
