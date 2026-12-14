(() => {
  const api = "/api/method/solua_home.api.color_card.";
  const names = {
    SH151077: "Noite Polar 1",
    SH151084: "Noite Polar 2",
    SH151015: "Natural 1",
    SH151039: "Natural 2",
    SH151114: "Morandi",
    SH151107: "Coleção Dourada",
    SH151046: "Coleção Sombra",
    SH151047: "Cortina aos quadrados",
  };
  const veryDarkCards = {
    SH151114: "/files/SH1511140077bd0077bd.png",
    SH151107: "/files/SH15110787732e87732e.png",
    SH151046: "/files/SH1510468bece58bece5.png",
  };
  const reference = (card) => card.order_code || card.template_code || card.item_code || "";
  const localized = (value, fallback = "") => value && !/\p{Script=Han}/u.test(value) ? value : fallback;
  const productName = (card) => names[card.template_code] || localized(card.name, localized(card.item_name, "Coleção " + reference(card)));
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
  const detailUrl = (card) => "/colors?" + new URLSearchParams({ q: reference(card) });
  const dimensions = (card) => {
    const size = String(card.spec_summary || "").match(/^\s*(\d+(?:[.,]\d+)?)\s*[*×x]\s*(\d+(?:[.,]\d+)?)\s*cm\s*$/i);
    return size ? size[1] + " × " + size[2] + " cm" : "";
  };
  const facts = (card) => [dimensions(card), card.stock_uom === "条" ? "Unidade: painel" : ""].filter(Boolean).join(" · ");
  const cover = (card) => {
    // SH151047 is approved for product information only.
    return card.template_code === "SH151047" ? "" : card.image;
  };
  const verifiedCards = {
    SH151077: ["/files/SH15107700ad5d00ad5d.png", "100% Blackout"],
    SH151084: ["/files/SH151084c5ef64c5ef64.png", "100% Blackout"],
    SH151015: ["/files/SH1510157703dc7703dc.png", "Natural"],
    SH151039: ["/files/SH1510395a74085a7408.png", "Natural"],
  };
  const lightLabel = (card) => {
    const entry = verifiedCards[card.template_code];
    if (entry && entry[0] === card.image) return entry[1];
    return veryDarkCards[card.template_code] === card.image && card.image ? "Muito escuro · 95%" : "";
  };
  const priority = (card) => {
    if (!cover(card)) return 4;
    if (lightLabel(card) === "100% Blackout") return 0;
    if (lightLabel(card) === "Natural") return 1;
    return 2;
  };
  const compareCards = (a, b) => priority(a) - priority(b) ||
    (priority(a) < 2 ? a.template_code.localeCompare(b.template_code) : 0);
  async function catalog() {
    const cards = [];
    let start = 0;
    do {
      const page = await request("get_public_catalog", { limit: 60, start });
      cards.push(...page.items);
      if (!Number.isInteger(page.next_start) || page.next_start <= start) break;
      start = page.next_start;
    } while (true);
    return cards.filter(reference).sort(compareCards);
  }
  const photo = (path, alt, zoom = false, loading = "lazy") => {
    if (typeof path !== "string" || !/^\/files\/[\w. %()-]+\.(png|jpe?g|webp|avif|gif)$/i.test(path) || /%(2f|5c)/i.test(path)) {
      return '<span class="media-empty">Imagem indisponível</span>';
    }
    const img = `<img src="${escape(path)}" alt="${escape(alt)}" width="650" height="650" loading="${loading}">`;
    return zoom ? `<a class="zoom" href="${escape(path)}" aria-label="${escape("Abrir imagem: " + alt)}">${img}</a>` : img;
  };

  async function request(method, params) {
    const response = await fetch(api + method + "?" + new URLSearchParams(params), {
      headers: { Accept: "application/json" },
    });
    if (!response.ok) throw new Error("HTTP " + response.status);
    return (await response.json()).message;
  }

  async function loadCatalog() {
    const grid = document.querySelector("#catalog-grid");
    const status = document.querySelector("#catalog-status");
    status.textContent = "A carregar as coleções…";
    try {
      const cards = await catalog();
      const hero = document.querySelector(".hero-copy");
      if (hero && cards.some(card => lightLabel(card) === "100% Blackout")) {
        hero.querySelector(".eyebrow").textContent = "SOLUA HOME · Noite Polar";
        hero.querySelector("h1").innerHTML = "100%<br><em>Blackout</em>";
        hero.querySelector(".hero-description").textContent = "Tecido 100% blackout, também em tons claros. A luz pode entrar pelas laterais, conforme a instalação.";
        hero.querySelector(".button").firstChild.textContent = "Ver Noite Polar ";
      }
      grid.innerHTML = cards.map((card) => {
        const title = productName(card);
        const image = cover(card);
        return `<article class="product-card">
          <a class="product-link" href="${escape(detailUrl(card))}">
            <div class="card-media">${photo(image, "")}</div>
            <div class="card-copy">
              <p class="reference">${escape(reference(card))}</p>
              <h3>${escape(title)}</h3>
              <p class="specs">${escape(facts(card) || "Medidas por confirmar")}</p>
              ${lightLabel(card) ? `<p class="light-label">${lightLabel(card)}</p>` : ""}
              <span class="card-action">${image ? "Ver cartela" : "Ver detalhes"} <span aria-hidden="true">↗</span></span>
            </div>
          </a>
        </article>`;
      }).join("");
      status.textContent = cards.length ? "" : "Ainda não há coleções disponíveis.";
    } catch {
      status.textContent = "Não foi possível carregar as coleções. Podes pesquisar directamente na cartela de cores.";
    }
  }

  async function loadShortcuts() {
    const section = document.querySelector("#color-shortcuts");
    if (!section) return;
    try {
      const shortcuts = (await catalog()).filter(cover);
      if (!shortcuts.length) return;
      section.querySelector("ul").innerHTML = shortcuts.map((card) =>
        `<li><a href="${escape(detailUrl(card))}"><span>${escape(productName(card))}</span><span class="reference">${escape(reference(card))}</span></a></li>`
      ).join("");
      section.hidden = false;
      document.querySelector("#color-browse").hidden = true;
    } catch {
      // The link to all collections remains available if shortcuts cannot load.
    }
  }

  async function loadColorCard() {
    const input = document.querySelector("#q");
    const status = document.querySelector("#color-status");
    const result = document.querySelector("#color-result");
    const query = new URLSearchParams(location.search).get("q")?.trim();
    if (!query) {
      status.textContent = "Encontra a referência na página da coleção ou na etiqueta da cortina.";
      loadShortcuts();
      return;
    }
    input.value = query;
    status.textContent = "A procurar a cartela…";
    try {
      const card = await request("get_public_color_card", { query });
      if (!card) {
        status.textContent = "Não encontrámos uma cartela com essa referência. Confirma o código ou explora as coleções.";
        loadShortcuts();
        return;
      }
      const title = productName(card);
      const variants = card.template_code === "SH151047" ? [] : card.variants || [];
      const image = cover(card);
      result.innerHTML = `<article class="color-result" aria-labelledby="color-result-title">
        <div class="result-summary">
          <div>
            <p class="reference">${escape(reference(card))}</p>
            <h2 id="color-result-title">${escape(title)}</h2>
            <p class="specs">${escape(facts(card) || "Medidas por confirmar")}</p>
            ${lightLabel(card) ? `<p class="light-label">${lightLabel(card)}</p>
              <p class="note">Classificação indicada na cartela. A luz pelas laterais depende da instalação.</p>` : ""}
            ${image ? '<p class="note">A cor pode variar com a luz e com o ecrã.</p>' : '<p class="note">A cartela desta coleção ainda não está disponível.</p>'}
          </div>
          ${image ? `<figure class="result-figure">
            <div class="result-media">${photo(image, "Cartela " + title, true, "eager")}</div>
            <figcaption>Selecciona a cartela para abrir a imagem em tamanho original.</figcaption>
          </figure>` : ""}
        </div>
        ${variants.length ? `<h3 class="variants-title">Cores por referência</h3>
          <ul class="variant-grid">${variants.map((variant) => {
            const code = reference(variant);
            const name = localized(variant.color_name, "Cor " + (variant.color_code || code));
            return `<li><div class="card-media">${photo(variant.image, name, true)}</div>
              <p>${escape(name)} <span class="reference">${escape(code)}</span></p></li>`;
          }).join("")}</ul>` : ""}
      </article>`;
      document.querySelector("#color-browse").hidden = true;
      status.textContent = "";
    } catch {
      status.textContent = "Não foi possível consultar a cartela agora. Tenta pesquisar novamente.";
    }
  }

  if (document.querySelector("#catalog-grid")) loadCatalog();
  if (document.querySelector("#color-search")) loadColorCard();
})();
