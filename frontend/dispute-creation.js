/* ============================================================
   CONFIG
============================================================ */
const API_BASE = "http://localhost:8000"; // Adjust to your backend

/* ============================================================
   STATE
============================================================ */
const state = {
  loggedIn: false,
  loginUser: null,
  verifiedCustomer: null,
  basket: [],
  lastLikelyMatches: [],
  lastAlreadyDisputed: [],
  lastQuery: ""
};

/* ============================================================
   HELPERS
============================================================ */
const $ = (id) => document.getElementById(id);

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 2200);
}

function showLoader() {
  $("pageLoader").classList.remove("hidden");
}

function hideLoader() {
  $("pageLoader").classList.add("hidden");
}

async function apiCall(endpoint, options = {}) {
  const res = await fetch(`${API_BASE}${endpoint}`, {
    headers: { "Content-Type": "application/json" },
    ...options
  });
  if (!res.ok) {
    const txt = await res.text().catch(() => "");
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return res.json();
}

function maskAccount(acct) {
  const s = String(acct || "");
  if (s.length <= 4) return "****";
  return "*".repeat(s.length - 4) + s.slice(-4);
}

/* ============================================================
   LOGIN
============================================================ */
function initLogin() {
  $("loginBtn").onclick = async () => {
    const username = $("loginUser").value.trim();
    const password = $("loginPass").value;
    $("authError").textContent = "";

    if (!username || !password) {
      $("authError").textContent = "Please enter username and password.";
      return;
    }

    try {
      showLoader();
      const result = await apiCall("/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password })
      });

      if (result.ok) {
        state.loggedIn = true;
        state.loginUser = result.user;
        $("authGate").classList.add("hidden");
        $("appRoot").classList.remove("hidden");
        toast("Logged in successfully");
      } else {
        $("authError").textContent = result.message || "Invalid credentials";
      }
    } catch (err) {
      console.error(err);
      $("authError").textContent = "Login failed. Please try again.";
    } finally {
      hideLoader();
    }
  };

  $("logoutBtn").onclick = () => {
    state.loggedIn = false;
    state.loginUser = null;
    state.verifiedCustomer = null;
    state.basket = [];
    $("authGate").classList.remove("hidden");
    $("appRoot").classList.add("hidden");
    toast("Logged out");
  };
}

/* ============================================================
   TABS
============================================================ */
function initTabs() {
  const tabs = document.querySelectorAll(".tabBtn");
  const panels = document.querySelectorAll(".tabPanel");

  tabs.forEach(tab => {
    tab.onclick = () => {
      const target = tab.dataset.tab;
      
      tabs.forEach(t => t.classList.remove("active"));
      tab.classList.add("active");

      panels.forEach(p => p.classList.remove("active"));
      const panel = target === "intake" ? $("panelIntake") : $("panelRegister");
      panel.classList.add("active");

      // Refresh register tab if switching to it
      if (target === "register") {
        refreshRegisterTab();
      }
    };
  });
}

/* ============================================================
   INTAKE TAB
============================================================ */
function initIntakeTab() {
  // Verify customer
  $("verifyBtn").onclick = async () => {
    const fullName = $("custFullName").value.trim();
    const dob = $("custDOB").value.trim();
    const mobile = $("custMobile").value.trim();

    if (!fullName || !dob || !mobile) {
      toast("Please provide Full Name, DOB, and Mobile");
      return;
    }

    try {
      showLoader();
      const result = await apiCall("/customer/verify", {
        method: "POST",
        body: JSON.stringify({ full_name: fullName, dob, mobile })
      });

      if (result.ok) {
        state.verifiedCustomer = result.customer;
        showCustomerCard(result.customer);
        $("matchingPanel").classList.remove("hidden");
        toast("Customer verified successfully");
      } else {
        toast(result.message || "Verification failed");
      }
    } catch (err) {
      console.error(err);
      toast("Verification failed. Please try again.");
    } finally {
      hideLoader();
    }
  };

  // Find matching transactions
  $("findBtn").onclick = async () => {
    if (!state.verifiedCustomer) {
      toast("Please verify customer first");
      return;
    }

    const query = $("queryInput").value.trim();
    if (!query) {
      toast("Please enter a search query");
      return;
    }

    state.lastQuery = query;

    try {
      showLoader();
      const result = await apiCall("/dispute/spot", {
        method: "POST",
        body: JSON.stringify({
          query,
          account_number: state.verifiedCustomer.account_number
        })
      });

      state.lastLikelyMatches = result.likely_matches || [];
      state.lastAlreadyDisputed = result.already_disputed || [];

      showQueryResult(result);
      renderLikelyMatches();
      renderAlreadyDisputed();
    } catch (err) {
      console.error(err);
      toast("Search failed. Please try again.");
    } finally {
      hideLoader();
    }
  };

  // Add to basket
  $("addToBasketBtn").onclick = () => {
    const checkboxes = document.querySelectorAll("#likelyBody input[type='checkbox']:checked");
    if (checkboxes.length === 0) {
      toast("Please select at least one transaction");
      return;
    }

    let added = 0;
    checkboxes.forEach(cb => {
      const txnId = cb.dataset.txnId;
      const existing = state.basket.find(t => String(t.txn_id) === String(txnId));
      if (!existing) {
        const txn = state.lastLikelyMatches.find(t => String(t.txn_id) === String(txnId));
        if (txn) {
          state.basket.push(txn);
          added++;
        }
      }
    });

    if (added > 0) {
      toast(`Added ${added} transaction(s) to basket`);
      renderBasket();
    } else {
      toast("Selected transactions already in basket");
    }
  };

  // Select all likely
  $("selectAllLikely").onchange = (e) => {
    const checkboxes = document.querySelectorAll("#likelyBody input[type='checkbox']");
    checkboxes.forEach(cb => cb.checked = e.target.checked);
  };

  // Clear basket
  $("clearBasketBtn").onclick = () => {
    state.basket = [];
    renderBasket();
    toast("Basket cleared");
  };
}

function showCustomerCard(cust) {
  $("custName").textContent = cust.full_name || "—";
  $("custMeta").textContent = `Account: ${maskAccount(cust.account_number)}`;
  $("custCard").classList.remove("hidden");
}

function showQueryResult(result) {
  const alert = $("queryAlert");
  alert.classList.remove("hidden", "success", "warning", "error");

  if (result.ok) {
    alert.classList.add("success");
    alert.textContent = result.message || "Matches found";
  } else {
    alert.classList.add("warning");
    alert.textContent = result.message || "No matches found";
  }
}

function renderLikelyMatches() {
  const tbody = $("likelyBody");
  tbody.innerHTML = "";

  if (state.lastLikelyMatches.length === 0) {
    $("likelySection").classList.add("hidden");
    return;
  }

  $("likelySection").classList.remove("hidden");
  $("selectAllLikely").checked = false;

  state.lastLikelyMatches.forEach(txn => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="checkbox" data-txn-id="${txn.txn_id}"/></td>
      <td>${txn.txn_id}</td>
      <td>${txn.date}</td>
      <td>${txn.merchant}</td>
      <td>$${Number(txn.amount).toFixed(2)}</td>
    `;
    tbody.appendChild(tr);
  });
}

function renderAlreadyDisputed() {
  const tbody = $("alreadyBody");
  tbody.innerHTML = "";

  if (state.lastAlreadyDisputed.length === 0) {
    $("alreadySection").classList.add("hidden");
    return;
  }

  $("alreadySection").classList.remove("hidden");

  state.lastAlreadyDisputed.forEach(txn => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${txn.txn_id}</td>
      <td>${txn.date}</td>
      <td>${txn.merchant}</td>
      <td>$${Number(txn.amount).toFixed(2)}</td>
      <td>${txn.dispute_status || "ACTIVE"}</td>
    `;
    tbody.appendChild(tr);
  });
}

function renderBasket() {
  const tbody = $("basketBody");
  tbody.innerHTML = "";

  if (state.basket.length === 0) {
    $("basketSection").classList.add("hidden");
    return;
  }

  $("basketSection").classList.remove("hidden");

  state.basket.forEach(txn => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${txn.txn_id}</td>
      <td>${txn.date}</td>
      <td>${txn.merchant}</td>
      <td>$${Number(txn.amount).toFixed(2)}</td>
    `;
    tbody.appendChild(tr);
  });
}

/* ============================================================
   REGISTER TAB
============================================================ */
function initRegisterTab() {
  $("registerBtn").onclick = async () => {
    if (!state.verifiedCustomer) {
      toast("Please verify customer first");
      return;
    }

    const mode = document.querySelector('input[name="disputeMode"]:checked').value;
    const reason = $("disputeReason").value.trim();

    if (!reason) {
      toast("Please provide a reason for dispute");
      return;
    }

    let txnsToRegister = [];
    if (mode === "selected") {
      if (state.basket.length === 0) {
        toast("Basket is empty. Please add transactions from Intake tab.");
        return;
      }
      txnsToRegister = state.basket;
    } else {
      if (state.lastLikelyMatches.length === 0) {
        toast("No matches available. Please run transaction matching first.");
        return;
      }
      txnsToRegister = state.lastLikelyMatches;
    }

    try {
      showLoader();
      const result = await apiCall("/dispute/register", {
        method: "POST",
        body: JSON.stringify({
          customer: state.verifiedCustomer,
          txns: txnsToRegister,
          reason
        })
      });

      if (result.case_ids && result.case_ids.length > 0) {
        showSuccessResult(result);
        state.basket = [];
        toast("Disputes registered successfully");
      } else {
        toast(result.message || "No new disputes were created");
      }
    } catch (err) {
      console.error(err);
      toast("Registration failed. Please try again.");
    } finally {
      hideLoader();
    }
  };
}

function refreshRegisterTab() {
  const cust = state.verifiedCustomer;
  
  if (!cust) {
    $("noCustomerMsg").classList.remove("hidden");
    $("registerContent").classList.add("hidden");
    return;
  }

  $("noCustomerMsg").classList.add("hidden");
  $("registerContent").classList.remove("hidden");

  // Render basket in register tab
  const tbody = $("registerBasketBody");
  tbody.innerHTML = "";

  if (state.basket.length === 0) {
    $("emptyBasket").classList.remove("hidden");
    $("registerBasketWrap").classList.add("hidden");
  } else {
    $("emptyBasket").classList.add("hidden");
    $("registerBasketWrap").classList.remove("hidden");

    state.basket.forEach(txn => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${txn.txn_id}</td>
        <td>${txn.date}</td>
        <td>${txn.merchant}</td>
        <td>$${Number(txn.amount).toFixed(2)}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  // Hide result card when switching back to register
  $("resultCard").classList.add("hidden");
}

function showSuccessResult(result) {
  const caseIds = result.case_ids || [];
  const provisional = result.provisional_credit || 0;
  const openToBuy = result.open_to_buy || 0;

  $("resultMeta").textContent = `Case IDs: ${caseIds.join(", ")}`;
  $("provisionalCredit").textContent = `$${Number(provisional).toFixed(2)}`;
  $("openToBuy").textContent = `$${Number(openToBuy).toFixed(2)}`;
  $("resultCard").classList.remove("hidden");

  // Clear form
  $("disputeReason").value = "";
}

/* ============================================================
   INIT
============================================================ */
(function init() {
  initLogin();
  initTabs();
  initIntakeTab();
  initRegisterTab();

  // Start on login screen
  $("authGate").classList.remove("hidden");
  $("appRoot").classList.add("hidden");
  hideLoader();
})();