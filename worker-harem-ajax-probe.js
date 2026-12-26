// HemenDöviz yedek fiyat API'si + Harem Altın AJAX uç noktası teşhis testi.
// Bu sürüm /api/prices adresindeki mevcut HemenDöviz JSON şemasını korur.
// Yeni Harem testleri /api/harem-probe adresinden çalışır; henüz Harem fiyatlarını
// üretim API'sine bağlamaz. Önce Harem'in birinci taraf AJAX yanıtını doğrular.

const HEMEN_UPSTREAM = "https://hemendoviz.com/feed";
const HAREM_BASE = "https://www.haremaltin.com";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function jsonResponse(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      ...CORS,
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store, no-cache, must-revalidate",
      ...extraHeaders,
    },
  });
}

async function requestHarem(path, method, body) {
  const url = HAREM_BASE + path;
  const headers = {
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.haremaltin.com/",
    "Cache-Control": "no-cache",
  };

  const options = {
    method,
    headers,
    redirect: "follow",
    cf: {
      cacheTtl: 0,
      cacheEverything: false,
    },
  };

  if (body !== undefined) {
    headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8";
    options.body = body;
  }

  const response = await fetch(url, options);
  const text = await response.text();

  let parsed = null;
  try {
    parsed = JSON.parse(text);
  } catch {
    // Yanıt JSON değilse metnin kısa bir kısmını teşhis çıktısında göster.
  }

  return {
    requestedUrl: url,
    method,
    httpStatus: response.status,
    ok: response.ok,
    contentType: response.headers.get("content-type"),
    isJson: parsed !== null,
    data: parsed,
    textPreview: parsed === null ? text.slice(0, 1200) : undefined,
  };
}

async function haremProbe() {
  // Harem'in eski sayfa entegrasyonlarında geçen farklı istek biçimlerini
  // ayrı ayrı sınar. Birinin 404 dönmesi diğer sonucu etkilemez.
  const tests = await Promise.all([
    requestHarem("/dashboard/ajax/altin", "GET"),
    requestHarem("/dashboard/ajax/altin", "POST", "dil_kodu=tr"),
    requestHarem("/dashboard/ajax/doviz", "POST", "dil_kodu=tr"),
  ]);

  return {
    source: "HaremAltin",
    testedAt: new Date().toISOString(),
    note: "Bu yalnızca teşhis yanıtıdır; veri şeması doğrulanmadan fiyat üretmez.",
    tests,
  };
}

async function hemenDovizPrices() {
  const response = await fetch(HEMEN_UPSTREAM, {
    headers: {
      "Accept": "application/json",
      "Cache-Control": "no-cache",
    },
    cf: {
      cacheTtl: 0,
      cacheEverything: false,
    },
  });

  if (!response.ok) {
    throw new Error("Feed HTTP " + response.status);
  }

  const data = await response.json();
  const gold = Object.fromEntries(
    (data.gold || []).map((item) => [item.code, item])
  );

  const map = {
    CEYREK: "CEYREKALTIN",
    YARIM: "YARIMALTIN",
    TAM: "TAMALTIN",
    ATA: "ATAALTIN",
    GRAM: "GRA",
  };

  const prices = {};
  for (const [key, code] of Object.entries(map)) {
    const value = Number(gold[code]?.buying);
    if (!Number.isFinite(value) || value <= 0) {
      throw new Error("Missing " + code);
    }
    prices[key] = value;
  }

  return {
    prices,
    updatedAt: data.updatedAt || new Date().toISOString(),
    fetchedAt: new Date().toISOString(),
    source: "HemenDoviz",
  };
}

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }

    if (request.method !== "GET") {
      return jsonResponse({ error: "Method not allowed" }, 405);
    }

    if (url.pathname === "/api/harem-probe") {
      try {
        return jsonResponse(await haremProbe());
      } catch (error) {
        return jsonResponse({
          source: "HaremAltin",
          error: String(error),
          testedAt: new Date().toISOString(),
        }, 502);
      }
    }

    if (url.pathname === "/api/prices") {
      try {
        return jsonResponse(await hemenDovizPrices());
      } catch (error) {
        return jsonResponse({ error: String(error) }, 502);
      }
    }

    return new Response("Not found", { status: 404, headers: CORS });
  },
};
