(function () {
  const list = document.getElementById("docs-list");
  const status = document.getElementById("docs-status");
  const keyInput = document.getElementById("docs-key");
  const tokenInput = document.getElementById("docs-token");
  keyInput.value = sessionStorage.getItem("apparition-docs-key") || "hk_demo_analyst_4e8d1a6c0f52";
  tokenInput.value = sessionStorage.getItem("apparition-docs-token") || "";
  keyInput.addEventListener("change", function () {
    sessionStorage.setItem("apparition-docs-key", keyInput.value.trim());
  });
  tokenInput.addEventListener("change", function () {
    sessionStorage.setItem("apparition-docs-token", tokenInput.value.trim());
  });

  function sample(schema, components, depth) {
    if (!schema || depth > 4) return null;
    if (schema.anyOf) {
      const concrete = schema.anyOf.find(function (item) { return item.type !== "null"; }) || schema.anyOf[0];
      return sample(concrete, components, depth + 1);
    }
    if (schema.$ref) {
      const name = schema.$ref.split("/").pop();
      return sample(components[name], components, depth + 1);
    }
    if (schema.example) return schema.example;
    if (schema.type === "object" || schema.properties) {
      const obj = {};
      Object.keys(schema.properties || {}).forEach(function (key) {
        obj[key] = sample(schema.properties[key], components, depth + 1);
      });
      return obj;
    }
    if (schema.type === "array") return [sample(schema.items, components, depth + 1)];
    if (schema.enum) return schema.enum[0];
    if (schema.type === "integer" || schema.type === "number") return 1;
    if (schema.type === "boolean") return true;
    return "";
  }

  function render(spec) {
    const components = (spec.components && spec.components.schemas) || {};
    const tags = {};
    Object.keys(spec.paths || {}).forEach(function (path) {
      const methods = spec.paths[path];
      Object.keys(methods).forEach(function (method) {
        if (["get", "post", "put", "patch", "delete"].indexOf(method) === -1) return;
        const op = methods[method];
        const tag = (op.tags && op.tags[0]) || "other";
        tags[tag] = tags[tag] || [];
        tags[tag].push({ method: method, path: path, op: op });
      });
    });
    list.innerHTML = "";
    Object.keys(tags).forEach(function (tag) {
      const heading = document.createElement("h2");
      heading.textContent = tag;
      heading.style.marginTop = "22px";
      list.appendChild(heading);
      tags[tag].forEach(function (item) {
        const card = document.createElement("article");
        card.className = "doc-card";
        const head = document.createElement("header");
        const method = document.createElement("span");
        method.className = "method";
        method.textContent = item.method.toUpperCase();
        const path = document.createElement("code");
        path.textContent = item.path;
        head.appendChild(method);
        head.appendChild(path);
        const summary = document.createElement("p");
        summary.textContent = item.op.summary || item.op.description || "";
        card.appendChild(head);
        card.appendChild(summary);
        const content = item.op.requestBody && item.op.requestBody.content && item.op.requestBody.content["application/json"];
        let example = "";
        if (content && content.schema) {
          const value = sample(content.schema, components, 0);
          if (value && typeof value === "object" && Object.keys(value).length) {
            example = JSON.stringify(value, null, 2);
          }
        }
        const tryBox = document.createElement("div");
        tryBox.className = "doc-try";
        const pathInput = document.createElement("input");
        pathInput.value = item.path;
        const body = document.createElement("textarea");
        body.placeholder = "JSON body";
        body.value = example;
        if (!content) body.hidden = true;
        const button = document.createElement("button");
        button.className = "btn";
        button.type = "button";
        button.textContent = "Send";
        const out = document.createElement("pre");
        out.className = "doc-out";
        out.hidden = true;
        button.addEventListener("click", async function () {
          sessionStorage.setItem("apparition-docs-key", keyInput.value.trim());
          sessionStorage.setItem("apparition-docs-token", tokenInput.value.trim());
          const headers = { Accept: "application/json" };
          if (keyInput.value.trim()) headers["X-API-Key"] = keyInput.value.trim();
          if (tokenInput.value.trim()) headers.Authorization = "Bearer " + tokenInput.value.trim();
          const options = { method: item.method.toUpperCase(), headers: headers };
          if (!body.hidden && body.value.trim()) {
            headers["Content-Type"] = "application/json";
            options.body = body.value;
          }
          button.disabled = true;
          try {
            const response = await fetch(pathInput.value, options);
            const text = await response.text();
            out.hidden = false;
            out.textContent = response.status + "\n" + text;
          } catch (err) {
            out.hidden = false;
            out.textContent = "The console could not be reached";
          } finally {
            button.disabled = false;
          }
        });
        tryBox.appendChild(pathInput);
        tryBox.appendChild(body);
        tryBox.appendChild(button);
        tryBox.appendChild(out);
        card.appendChild(tryBox);
        list.appendChild(card);
      });
    });
    status.textContent = "Spec loaded from this server. Health and login do not need a key.";
  }

  fetch("/openapi.json")
    .then(function (response) { return response.json(); })
    .then(render)
    .catch(function () { status.textContent = "Could not load /openapi.json."; });
})();
