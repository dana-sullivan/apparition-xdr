(function () {
  const toaster = document.querySelector("[data-toaster]");

  function showToast(message, kind) {
    if (!toaster || !message) return;
    const el = document.createElement("div");
    el.className = "toast " + (kind || "ok");
    el.textContent = message;
    toaster.appendChild(el);
    setTimeout(function () { el.remove(); }, 3800);
  }

  const pending = sessionStorage.getItem("apparition-toast");
  if (pending) {
    sessionStorage.removeItem("apparition-toast");
    try {
      const parsed = JSON.parse(pending);
      showToast(parsed.message, parsed.kind);
    } catch (err) {
      /* ignore a corrupt toast */
    }
  }

  const savedKey = sessionStorage.getItem("apparition-new-key");
  const reveal = document.querySelector("[data-key-reveal]");
  if (savedKey && reveal) {
    sessionStorage.removeItem("apparition-new-key");
    try {
      const parsed = JSON.parse(savedKey);
      reveal.hidden = false;
      reveal.querySelector("[data-key-user]").textContent = parsed.username || "user";
      reveal.querySelector("[data-key-value]").textContent = parsed.api_key || "";
    } catch (err) {
      reveal.hidden = true;
    }
  }
  document.querySelector("[data-key-dismiss]")?.addEventListener("click", function () {
    if (reveal) reveal.hidden = true;
  });

  function flash(message, kind) {
    sessionStorage.setItem("apparition-toast", JSON.stringify({ message: message, kind: kind }));
  }

  document.querySelector("[data-nav-toggle]")?.addEventListener("click", function () {
    document.body.classList.add("nav-open");
  });
  document.querySelector("[data-nav-close]")?.addEventListener("click", function () {
    document.body.classList.remove("nav-open");
  });

  document.querySelectorAll("[data-fill-user]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const user = document.querySelector("[name=username]");
      const pass = document.querySelector("[name=password]");
      if (user) user.value = btn.dataset.fillUser || "";
      if (pass) pass.value = btn.dataset.fillPass || "";
      if (pass) pass.focus();
    });
  });

  async function send(url, options) {
    const response = await fetch(url, {
      credentials: "same-origin",
      method: options.method || "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Apparition-Source": "ui",
      },
      body: options.body,
    });
    let body = null;
    try {
      body = await response.json();
    } catch (err) {
      body = null;
    }
    return { response: response, body: body };
  }

  function rememberKey(data) {
    if (!data || !data.api_key) return;
    sessionStorage.setItem("apparition-new-key", JSON.stringify({
      username: data.username || "",
      api_key: data.api_key,
    }));
  }

  document.querySelectorAll("[data-action]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      if (btn.dataset.busy === "1") return;
      btn.dataset.busy = "1";
      btn.classList.add("busy");
      const label = btn.textContent;
      btn.textContent = "Working…";
      try {
        const result = await send(btn.dataset.url, {
          method: btn.dataset.method || "POST",
          body: btn.dataset.body || "{}",
        });
        if (!result.response.ok || !result.body || result.body.ok === false) {
          const message = result.body && result.body.error ? result.body.error.message : "The action failed";
          showToast(message, "error");
          return;
        }
        if (btn.dataset.reveal === "key") rememberKey(result.body.data);
        flash(btn.dataset.success || "Saved", "ok");
        window.location.reload();
      } catch (err) {
        showToast("The console could not be reached", "error");
      } finally {
        btn.dataset.busy = "0";
        btn.classList.remove("busy");
        btn.textContent = label;
      }
    });
  });

  document.querySelectorAll("form[data-json]").forEach(function (form) {
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      const submit = form.querySelector("[type=submit]");
      if (submit) {
        submit.disabled = true;
        submit.classList.add("busy");
      }
      const payload = {};
      for (const el of form.elements) {
        if (!el.name || el.disabled) continue;
        if (el.value === "") continue;
        if (el.dataset.type === "int") payload[el.name] = Number(el.value);
        else if (el.dataset.type === "bool") payload[el.name] = el.value === "true";
        else payload[el.name] = el.value;
      }
      try {
        const result = await send(form.dataset.url, {
          method: form.dataset.method || "POST",
          body: JSON.stringify(payload),
        });
        if (!result.response.ok || !result.body || result.body.ok === false) {
          const message = result.body && result.body.error ? result.body.error.message : "The action failed";
          showToast(message, "error");
          if (submit) {
            submit.disabled = false;
            submit.classList.remove("busy");
          }
          return;
        }
        if (form.dataset.reveal === "key") rememberKey(result.body.data);
        flash(form.dataset.success || "Saved", "ok");
        window.location.reload();
      } catch (err) {
        showToast("The console could not be reached", "error");
        if (submit) {
          submit.disabled = false;
          submit.classList.remove("busy");
        }
      }
    });
  });

  document.querySelectorAll("[data-expand]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const row = document.getElementById(btn.dataset.expand);
      if (!row) return;
      row.hidden = !row.hidden;
      btn.textContent = row.hidden ? "JSON" : "Hide";
    });
  });
})();
