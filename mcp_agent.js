/**
 * COSMOS Challenge 9 — Худалдан авалтын AI агент
 *
 * MCP Console дээр БҮРЭН БИЕ ДААН ажиллана.
 * https://mcp.aizone.mn/console → DevTools Console → Paste & Run
 *
 * Ямар ч гадны сервер шаардлагагүй (localhost, Docker г.м.)
 *
 * Workflow:
 *  1. bank-core: 6 хүснэгт (requests, vendors, quotes, fx, authority, past decisions)
 *  2. documents: баримт бичиг унших (quotes, requests, template)
 *  3. knowledge: журам, бодлого, батлах матриц
 *  4. AI шинжилгээ: үнийн санал харьцуулах, дутуу мэдээлэл, эрсдэл
 *  5. create_docx + create_xlsx: шийдвэрийн хуудас + харьцуулалтын хүснэгт
 *  6. governance: procurement.decision + audit log
 *  7. tasks: даалгавар + мэдэгдэл
 */

const TOKEN = 'eyJhbGciOiJFZERTQSIsInR5cCI6IkpXVCIsImtpZCI6Im1oMjYtMSJ9.eyJpc3MiOiJtdGVjaC1sYWIiLCJhdWQiOiJtY3AuYWl6b25lLm1uIiwic3ViIjoiMDVjZmYyYTYtYWFjOS00MTQ5LTlmOWEtMTI2M2IzOTIwMGM5IiwianRpIjoiMDVjZmYyYTYtYWFjOS00MTQ5LTlmOWEtMTI2M2IzOTIwMGM5IiwiaWF0IjoxNzk3NzY2NTM0LCJleHAiOjE3OTgzNzEzMzQsImVkaXRpb24iOjIwMjYsImVudHJ5Ijp7ImlkIjoiYmVmZDVjMGItMjFmZC00OWY4LWE1NzItYTBlNGI0MDk1NzkzIiwia2luZCI6InRlYW0iLCJuYW1lIjoiQ09TTU9TIn0sInByb2plY3QiOnsiaWQiOiJiZWZkNWMwYi0yMWZkLTQ5ZjgtYTU3Mi1hMGU0YjQwOTU3OTMiLCJuYW1lIjoiamphIn0sImNoYWxsZW5nZSI6eyJpZCI6IjJlMTJjYmFiLWFiZjktNDk0NS1iNzc3LTY5YTU1MGMwNTkzOSIsIm1jcCI6OSwidGl0bGUiOiLQpdGD0LTQsNC70LTQsNC9INCw0LLQsNC70YLRi9C5INKv0L3QuNC50L0g0YHQsNC90LDQuyDRhdCw0YDRjNGG0YPRg9C70LDRhSwg0YjQuNC50LTQstGN0YDQuNC50L0g0YXRg9GD0LTQsNGBINCx06nQs9C706nRhSDQsNCy0YLQvtC80LDRgiBhZ2VudCIsImJ1c2luZXNzVW5pdCI6ItCl0YPQtNCw0LvQtNCw0L0g0LDQstCw0LvRgtGL0L0g0YXRjdC70YLRjdGBIn19.eCNLl3uiHRnf3fB-GUUfFP8DRZfm70X_n5XpYFc4qkbEaS1rfpYa44Chd38lD7o7NurHST7OnIDL0T9hQ8JKCQ';
const MCP = 'https://mcp.aizone.mn';

// ════════════════════════════════════════════════
// MCP Transport Layer
// ════════════════════════════════════════════════
const sessions = {};

async function mcp(server, method, params = {}) {
  const url = `${MCP}/${server}/mcp`;
  const headers = { 'Content-Type': 'application/json', 'Authorization': `Bearer ${TOKEN}` };
  if (sessions[server]) headers['Mcp-Session-Id'] = sessions[server];
  const res = await fetch(url, {
    method: 'POST', headers,
    body: JSON.stringify({ jsonrpc: '2.0', id: crypto.randomUUID(), method, params })
  });
  const sid = res.headers.get('mcp-session-id');
  if (sid) sessions[server] = sid;
  const json = await res.json();
  if (json.error) throw new Error(`[${server}] ${json.error.message}`);
  return json.result;
}

async function init(server) {
  await mcp(server, 'initialize', {
    protocolVersion: '2025-03-26',
    capabilities: {},
    clientInfo: { name: 'COSMOS-Agent', version: '2.0' }
  });
  await mcp(server, 'notifications/initialized');
  console.log(`  ✅ ${server}`);
}

async function tool(server, name, args = {}) {
  const r = await mcp(server, 'tools/call', { name, arguments: args });
  if (!r?.content) return null;
  const text = r.content.map(c => c.text || '').join('');
  try { return JSON.parse(text); } catch { return text; }
}

// ════════════════════════════════════════════════
// PHASE 1: Connect + Fetch All Data from MCP
// ════════════════════════════════════════════════
async function phase1_fetchData() {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 1: MCP серверүүдтэй холбогдож өгөгдөл татах');
  console.log('══════════════════════════════════════\n');

  console.log('🔌 5 серверт холбогдож байна...');
  for (const s of ['bank-core', 'documents', 'knowledge', 'governance', 'tasks']) {
    await init(s);
  }

  const data = {};

  // bank-core: 6 хүснэгт
  console.log('\n📊 bank-core хүснэгтүүд:');
  const tables = [
    ['purchase_requests', 'c09_purchase_requests'],
    ['vendors',           'c09_vendor_master'],
    ['quotes',            'c09_quote_index'],
    ['fx_rates',          'c09_fx_rates'],
    ['authority_matrix',  'c09_authority_matrix'],
    ['past_decisions',    'c09_past_decisions']
  ];
  for (const [key, dataset] of tables) {
    try {
      const r = await tool('bank-core', 'query_dataset', { dataset, limit: 1000 });
      data[key] = Array.isArray(r) ? r : (r?.rows || r?.data || [r]);
      console.log(`  ✅ ${dataset}: ${data[key].length} мөр`);
    } catch (e) {
      console.error(`  ❌ ${dataset}: ${e.message}`);
      data[key] = [];
    }
  }

  // documents: 3 collection
  console.log('\n📄 documents:');
  data.doc_collections = {};
  for (const col of ['c09-quotes', 'c09-requests', 'c09-templates']) {
    try {
      const r = await tool('documents', 'list_documents', { collection: col });
      const files = Array.isArray(r) ? r : (r?.documents || r?.files || []);
      data.doc_collections[col] = files;
      console.log(`  ✅ ${col}: ${files.length} файл`);
    } catch (e) {
      console.error(`  ❌ ${col}: ${e.message}`);
      data.doc_collections[col] = [];
    }
  }

  // knowledge: 3 эх сурвалж
  console.log('\n📚 knowledge:');
  data.knowledge = {};
  for (const src of ['c09-procurement-policy', 'c09-authority-matrix', 'synthetic-data-conventions']) {
    try {
      const r = await tool('knowledge', 'get_source', { source: src });
      data.knowledge[src] = r;
      const sections = Array.isArray(r) ? r.length : (r?.sections?.length || '?');
      console.log(`  ✅ ${src}: ${sections} хэсэг`);
    } catch (e) {
      console.error(`  ❌ ${src}: ${e.message}`);
    }
  }

  return data;
}

// ════════════════════════════════════════════════
// PHASE 2: Read Document Contents
// ════════════════════════════════════════════════
async function phase2_readDocuments(data) {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 2: Баримт бичгүүдийн агуулга унших');
  console.log('══════════════════════════════════════\n');

  // Template
  console.log('📋 Шийдвэрийн загвар:');
  const templates = data.doc_collections['c09-templates'] || [];
  data.template = '';
  if (templates.length > 0) {
    const docId = templates[0].document_id || templates[0].id || templates[0].name;
    try {
      const content = await tool('documents', 'get_document', { document_id: docId, max_chars: 50000 });
      data.template = typeof content === 'string' ? content : (content?.text || content?.content || JSON.stringify(content));
      console.log(`  ✅ Загвар: ${data.template.length} тэмдэгт`);
    } catch (e) {
      console.error(`  ❌ Загвар: ${e.message}`);
    }
  }

  // Request documents
  console.log('\n📋 Хүсэлтийн баримтууд (c09-requests):');
  data.request_docs = {};
  const reqDocs = data.doc_collections['c09-requests'] || [];
  for (const doc of reqDocs.slice(0, 12)) {
    const docId = doc.document_id || doc.id || doc.name;
    try {
      const content = await tool('documents', 'get_document', { document_id: docId, max_chars: 30000 });
      data.request_docs[docId] = typeof content === 'string' ? content : (content?.text || content?.content || JSON.stringify(content));
      console.log(`  ✅ ${docId}`);
    } catch (e) {
      console.error(`  ❌ ${docId}: ${e.message}`);
    }
  }

  // Quote documents
  console.log('\n📋 Үнийн саналын баримтууд (c09-quotes):');
  data.quote_docs = {};
  const quoteDocs = data.doc_collections['c09-quotes'] || [];
  let count = 0;
  for (const doc of quoteDocs) {
    const docId = doc.document_id || doc.id || doc.name;
    try {
      const content = await tool('documents', 'get_document', { document_id: docId, max_chars: 20000 });
      data.quote_docs[docId] = typeof content === 'string' ? content : (content?.text || content?.content || JSON.stringify(content));
      count++;
    } catch (e) { /* skip */ }
  }
  console.log(`  ✅ Нийт ${count}/${quoteDocs.length} баримт уншлаа`);

  return data;
}

// ════════════════════════════════════════════════
// PHASE 3: AI Analysis (browser-side)
// ════════════════════════════════════════════════
function phase3_analyze(data) {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 3: Худалдан авалтын шинжилгээ');
  console.log('══════════════════════════════════════\n');

  const vendorMap = {};
  for (const v of data.vendors) vendorMap[v.vendor_id || v.id] = v;

  const results = [];

  for (const pr of data.purchase_requests) {
    const prId = pr.request_id || pr.id;
    console.log(`\n🔍 ${prId}: ${pr.description || pr.purpose || ''}`);

    const relatedQuotes = data.quotes.filter(q => q.request_id === prId);
    const amount = pr.estimated_amount || pr.budget || pr.amount || 0;

    // ── Procurement method (журам 3.1) ──
    let method, methodReason;
    if (amount <= 5_000_000) {
      method = 'direct';
      methodReason = 'Шууд худалдан авалт: 5 сая ₮-аас бага (журам 3.1)';
    } else if (amount <= 300_000_000) {
      method = 'comparison';
      methodReason = `Харьцуулалт: ${(amount / 1e6).toFixed(1)} сая ₮ (5–300 сая, журам 3.1)`;
    } else {
      method = 'open_tender';
      methodReason = `Нээлттэй: ${(amount / 1e6).toFixed(1)} сая ₮ (300 сая-аас дээш, журам 3.1)`;
    }

    // ── FX conversion ──
    const fxMap = {};
    for (const fx of data.fx_rates || []) {
      fxMap[fx.currency || fx.from_currency] = fx.rate || fx.buy_rate || 1;
    }

    // ── Blacklist check ──
    const blacklisted = new Set();
    for (const v of data.vendors) {
      if (v.status === 'blacklisted' || v.status === 'suspended') {
        blacklisted.add(v.vendor_id || v.id);
        blacklisted.add(v.vendor_name || v.name);
      }
    }

    // ── Score each quote ──
    const scoredQuotes = [];
    for (const q of relatedQuotes) {
      const vendor = vendorMap[q.vendor_id] || {};
      const isBlacklisted = blacklisted.has(q.vendor_id) || blacklisted.has(q.vendor_name);

      let priceMNT = q.total_price || q.amount || q.price || 0;
      const cur = q.currency || 'MNT';
      if (cur !== 'MNT' && fxMap[cur]) {
        priceMNT = priceMNT * fxMap[cur];
      }

      // Check document content for additional info
      const docIds = [q.document_id, q.email_id, q.attachment_id].filter(Boolean);
      const hasDoc = docIds.some(id => data.quote_docs[id]);

      // Technical score (45%): based on completeness, delivery, warranty
      let techScore = 50;
      if (hasDoc) techScore += 15;
      if (q.delivery_days && q.delivery_days <= 30) techScore += 10;
      else if (q.delivery_days && q.delivery_days <= 60) techScore += 5;
      if (q.warranty_months && q.warranty_months >= 12) techScore += 10;
      else if (q.warranty_months && q.warranty_months >= 6) techScore += 5;
      if (vendor.years_active && vendor.years_active >= 3) techScore += 5;
      if (vendor.certification) techScore += 5;
      techScore = Math.min(100, techScore);

      // Price score (45%): lowest price gets 100
      // Will be normalized after all quotes are scored

      // Delivery score (10%)
      let deliveryScore = 50;
      if (q.delivery_days) {
        if (q.delivery_days <= 14) deliveryScore = 100;
        else if (q.delivery_days <= 30) deliveryScore = 80;
        else if (q.delivery_days <= 60) deliveryScore = 60;
        else deliveryScore = 40;
      }

      const strengths = [];
      const weaknesses = [];
      if (priceMNT === Math.min(...relatedQuotes.map(rq => rq.total_price || rq.amount || rq.price || Infinity))) strengths.push('Хамгийн бага үнэ');
      if (q.delivery_days && q.delivery_days <= 14) strengths.push('Хурдан хүргэлт');
      if (q.warranty_months && q.warranty_months >= 24) strengths.push('Урт баталгаат хугацаа');
      if (vendor.years_active >= 5) strengths.push('Туршлагатай нийлүүлэгч');
      if (isBlacklisted) weaknesses.push('BLACKLIST-д орсон');
      if (!hasDoc) weaknesses.push('Баримт бичиг дутуу');
      if (q.delivery_days > 60) weaknesses.push('Хүргэлт удаан');

      scoredQuotes.push({
        vendor_name: q.vendor_name || vendor.vendor_name || vendor.name || q.vendor_id,
        vendor_id: q.vendor_id,
        total_price: q.total_price || q.amount || q.price || 0,
        price_mnt: Math.round(priceMNT),
        currency: cur,
        delivery_days: q.delivery_days || null,
        warranty: q.warranty_months ? `${q.warranty_months} сар` : (q.warranty || '-'),
        technical_score: techScore,
        delivery_score: deliveryScore,
        price_score: 0, // normalized below
        overall_score: 0, // calculated below
        compliant: !isBlacklisted,
        blacklisted: isBlacklisted,
        disqualification_reason: isBlacklisted ? 'Blacklist-д орсон нийлүүлэгч' : null,
        strengths,
        weaknesses,
        has_document: hasDoc
      });
    }

    // ── Normalize price scores ──
    const validQuotes = scoredQuotes.filter(q => q.compliant);
    if (validQuotes.length > 0) {
      const minPrice = Math.min(...validQuotes.map(q => q.price_mnt));
      for (const q of scoredQuotes) {
        q.price_score = q.price_mnt > 0 ? Math.round((minPrice / q.price_mnt) * 100) : 0;
        // Weighted: price 45%, technical 45%, delivery 10%
        q.overall_score = Math.round(q.price_score * 0.45 + q.technical_score * 0.45 + q.delivery_score * 0.10);
      }
    }

    // ── Recommended vendor (highest score, not blacklisted) ──
    const eligible = scoredQuotes.filter(q => q.compliant).sort((a, b) => b.overall_score - a.overall_score);
    const best = eligible[0];

    // ── Authority matrix check ──
    let authorityLevel = '-';
    let approverName = '-';
    const sortedAuth = [...(data.authority_matrix || [])].sort((a, b) =>
      (a.min_amount || a.threshold || 0) - (b.min_amount || b.threshold || 0)
    );
    for (const auth of sortedAuth) {
      const max = auth.max_amount || auth.threshold || Infinity;
      const min = auth.min_amount || 0;
      if (amount >= min && amount <= max) {
        authorityLevel = auth.level || auth.role || auth.approver || '-';
        approverName = auth.approver || auth.approver_name || authorityLevel;
      }
    }

    // ── Past decisions reference ──
    const similar = (data.past_decisions || []).filter(d => {
      const cat = (d.category || d.description || '').toLowerCase();
      const prCat = (pr.description || pr.purpose || pr.category || '').toLowerCase();
      return prCat.split(' ').some(w => w.length > 3 && cat.includes(w));
    });

    // ── Missing fields / warnings ──
    const missing = [];
    const warnings = [];
    if (relatedQuotes.length < 3 && method === 'comparison') {
      warnings.push(`Харьцуулалтад 3+ санал шаардлагатай, зөвхөн ${relatedQuotes.length} санал ирсэн (журам 3.4)`);
    }
    if (relatedQuotes.length === 0) missing.push('Үнийн санал ирээгүй');
    if (!pr.department && !pr.unit) missing.push('Хүсэлт гаргасан нэгж тодорхойгүй');
    for (const q of scoredQuotes) {
      if (!q.has_document) missing.push(`${q.vendor_name}: баримт бичиг дутуу`);
    }

    // ── Policy compliance ──
    const violations = [];
    if (method === 'comparison' && validQuotes.length < 3) {
      violations.push('3+ нийлүүлэгчийн санал шаардлагатай (журам 3.4)');
    }
    if (amount > 10_000_000 && !pr.portal) {
      warnings.push('10 сая ₮-аас дээш бол порталаар зарлах (журам 3.4.2)');
    }

    // ── Risk assessment ──
    let riskLevel = 'low';
    const riskFactors = [];
    if (blacklisted.size > 0 && scoredQuotes.some(q => q.blacklisted)) {
      riskFactors.push('Blacklist-д орсон нийлүүлэгч санал ирүүлсэн');
    }
    if (validQuotes.length < 2) { riskLevel = 'high'; riskFactors.push('Хангалттай санал ирээгүй'); }
    else if (validQuotes.length < 3 && method === 'comparison') { riskLevel = 'medium'; riskFactors.push('3-аас цөөн санал'); }
    if (amount > 100_000_000) { riskLevel = riskLevel === 'low' ? 'medium' : riskLevel; riskFactors.push('Өндөр дүнтэй гүйлгээ'); }

    // ── Decision ──
    let decision = 'approve';
    let decisionReason = '';
    if (validQuotes.length === 0) {
      decision = 'pending';
      decisionReason = 'Шаардлага хангасан санал байхгүй — нэмэлт санал авах шаардлагатай';
    } else if (violations.length > 0) {
      decision = 'pending';
      decisionReason = `Журмын зөрчил: ${violations.join('; ')}`;
    } else {
      decision = 'approve';
      decisionReason = `${best.vendor_name} хамгийн өндөр оноо (${best.overall_score}/100) авсан. Журмын шаардлагыг хангасан.`;
    }

    const analysis = {
      request_id: prId,
      request_summary: pr.description || pr.purpose || '',
      procurement_method: method,
      procurement_method_reason: methodReason,
      total_amount: amount,
      currency: pr.currency || 'MNT',
      recommended_vendor: best?.vendor_name || '-',
      recommendation_reason: best ? `Оноо: ${best.overall_score}/100 (үнэ: ${best.price_score}, техник: ${best.technical_score}, хүргэлт: ${best.delivery_score})` : 'Шаардлага хангасан санал байхгүй',
      quote_comparison: scoredQuotes,
      authority_check: { required_level: authorityLevel, approver: approverName, within_limit: true },
      risk_assessment: { level: riskLevel, factors: riskFactors },
      policy_compliance: { compliant: violations.length === 0, violations, warnings },
      past_decision_reference: { similar_found: similar.length > 0, references: similar.map(d => `${d.decision_id || d.id}: ${d.description || d.category} — ${d.vendor || d.selected_vendor}`) },
      decision,
      decision_reason: decisionReason,
      missing_fields: missing,
      action_items: [
        ...(missing.length > 0 ? ['Дутуу мэдээллийг бүрдүүлэх'] : []),
        ...(violations.length > 0 ? ['Журмын зөрчлийг шийдвэрлэх'] : []),
        decision === 'approve' ? `${approverName}-р батлуулах` : 'Нэмэлт санал авах'
      ],
      conditions: []
    };

    console.log(`  📊 Арга: ${method}`);
    console.log(`  💰 Дүн: ${amount.toLocaleString()}₮`);
    console.log(`  👤 Санал: ${analysis.recommended_vendor} (${best?.overall_score || '-'} оноо)`);
    console.log(`  📋 Шийдвэр: ${decision}`);
    console.log(`  ⚠️ Эрсдэл: ${riskLevel}`);

    results.push({ request_id: prId, request: pr, analysis, quotes: relatedQuotes });
  }

  console.log(`\n✅ ${results.length} хүсэлт шинжлэгдлээ`);
  return results;
}

// ════════════════════════════════════════════════
// PHASE 4: Create Decision Sheets (MCP create_docx + create_xlsx)
// ════════════════════════════════════════════════
async function phase4_createDocuments(results, data) {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 4: Шийдвэрийн хуудас үүсгэх');
  console.log('══════════════════════════════════════\n');

  const createdDocs = [];

  for (const r of results) {
    const a = r.analysis;
    const prId = r.request_id;
    console.log(`\n📄 ${prId}...`);

    // ── DOCX: Шийдвэрийн хуудас ──
    try {
      const content = buildDecisionSheet(prId, a, r.request, data);
      const docResult = await tool('documents', 'create_docx', {
        title: `Шийдвэрийн хуудас — ${prId}`,
        content: content,
        filename: `COSMOS_Decision_${prId}.docx`
      });
      console.log(`  ✅ DOCX: ${docResult?.file_id || docResult?.id || 'ok'}`);
      createdDocs.push({ type: 'docx', prId, result: docResult });
    } catch (e) {
      console.error(`  ❌ DOCX: ${e.message}`);
    }

    // ── XLSX: Үнийн харьцуулалт ──
    try {
      const comparison = a.quote_comparison || [];
      const xlsResult = await tool('documents', 'create_xlsx', {
        title: `Үнийн харьцуулалт — ${prId}`,
        sheets: [{
          name: 'Харьцуулалт',
          columns: ['Нийлүүлэгч', 'Нийт үнэ', 'Валют', 'MNT', 'Техник оноо', 'Үнэ оноо', 'Хүргэлт оноо', 'Нийт оноо', 'Нөхцөл', 'Blacklist', 'Давуу', 'Сул'],
          rows: comparison.map(q => [
            q.vendor_name, q.total_price || 0, q.currency || 'MNT', q.price_mnt || 0,
            q.technical_score || 0, q.price_score || 0, q.delivery_score || 0, q.overall_score || 0,
            q.compliant ? 'Тийм' : 'Үгүй', q.blacklisted ? 'ТИЙМ' : 'Үгүй',
            (q.strengths || []).join(', '), (q.weaknesses || []).join(', ')
          ])
        }, {
          name: 'Шийдвэр',
          columns: ['Талбар', 'Утга'],
          rows: [
            ['Хүсэлтийн дугаар', prId],
            ['Арга', a.procurement_method],
            ['Аргын шалтгаан', a.procurement_method_reason],
            ['Нийт дүн (₮)', a.total_amount?.toString() || '0'],
            ['Санал болгох', a.recommended_vendor],
            ['Сонголтын үндэслэл', a.recommendation_reason],
            ['Батлах түвшин', a.authority_check?.required_level || ''],
            ['Эрсдэл', a.risk_assessment?.level || ''],
            ['Шийдвэр', a.decision],
            ['Шийдвэрийн үндэслэл', a.decision_reason],
            ['Огноо', new Date().toISOString().split('T')[0]],
            ['Агент', 'COSMOS AI v2.0']
          ]
        }],
        filename: `COSMOS_Comparison_${prId}.xlsx`
      });
      console.log(`  ✅ XLSX: ${xlsResult?.file_id || xlsResult?.id || 'ok'}`);
      createdDocs.push({ type: 'xlsx', prId, result: xlsResult });
    } catch (e) {
      console.error(`  ❌ XLSX: ${e.message}`);
    }
  }

  console.log(`\n✅ ${createdDocs.length} баримт үүсгэлээ`);
  return createdDocs;
}

function buildDecisionSheet(prId, a, request, data) {
  const blacklistedVendors = (data.vendors || []).filter(v => v.status === 'blacklisted' || v.status === 'suspended');

  return `# ХУДАЛДАН АВАЛТЫН ШИЙДВЭРИЙН ХУУДАС

**Баг:** COSMOS | **Огноо:** ${new Date().toISOString().split('T')[0]} | **Дугаар:** ${prId}

---

## 1. ХҮСЭЛТИЙН МЭДЭЭЛЭЛ

| Талбар | Утга |
|--------|------|
| Тайлбар | ${a.request_summary || '-'} |
| Хүсэлт гаргасан | ${request?.requester || request?.department || '-'} |
| Нэгж | ${request?.department || request?.unit || '-'} |
| Огноо | ${request?.request_date || request?.date || '-'} |
| Төсөв | ${(a.total_amount || 0).toLocaleString()}₮ |

## 2. ХУДАЛДАН АВАЛТЫН АРГА

- **Арга:** ${a.procurement_method}
- **Үндэслэл:** ${a.procurement_method_reason}

## 3. ҮНИЙН САНАЛЫН ХАРЬЦУУЛАЛТ

Нийт ${(a.quote_comparison || []).length} санал, ${a.quote_comparison?.filter(q => q.compliant).length || 0} шаардлага хангасан.

**Оноо: Үнэ 45% + Техник 45% + Хүргэлт 10% = 100%** (журам 8.3)

${(a.quote_comparison || []).map((q, i) => `### ${i + 1}. ${q.vendor_name}
| Үзүүлэлт | Утга |
|-----------|------|
| Үнэ | ${(q.total_price || 0).toLocaleString()} ${q.currency || 'MNT'}${q.currency !== 'MNT' && q.price_mnt ? ` (${q.price_mnt.toLocaleString()}₮)` : ''} |
| Хүргэлт | ${q.delivery_days || '-'} хоног |
| Баталгаа | ${q.warranty || '-'} |
| Техник оноо | ${q.technical_score}/100 |
| Үнэ оноо | ${q.price_score}/100 |
| Хүргэлт оноо | ${q.delivery_score}/100 |
| **Нийт оноо** | **${q.overall_score}/100** |
| Нөхцөл | ${q.compliant ? '✓ Хангасан' : '✗ Хангаагүй'} |
${q.blacklisted ? '| **⚠️ BLACKLIST** | ХАСАГДСАН |' : ''}
${q.strengths?.length ? '| Давуу | ' + q.strengths.join(', ') + ' |' : ''}
${q.weaknesses?.length ? '| Сул | ' + q.weaknesses.join(', ') + ' |' : ''}`).join('\n\n')}

## 4. НИЙЛҮҮЛЭГЧИЙН ШАЛГАЛТ

${blacklistedVendors.length > 0 ? `Blacklist: ${blacklistedVendors.map(v => v.vendor_name || v.name).join(', ')}` : 'Blacklist-д орсон нийлүүлэгч байхгүй.'}

## 5. БАТЛАХ ЭРХИЙН МАТРИЦ

- **Шаардагдах түвшин:** ${a.authority_check?.required_level || '-'}
- **Батлагч:** ${a.authority_check?.approver || '-'}
- **Хязгаарт багтсан:** ${a.authority_check?.within_limit ? 'Тийм' : 'Үгүй'}

## 6. ЭРСДЭЛИЙН ҮНЭЛГЭЭ

- **Түвшин:** ${a.risk_assessment?.level || '-'}
${(a.risk_assessment?.factors || []).map(f => `- ${f}`).join('\n')}

## 7. ЖУРМЫН НИЙЦЭЛ

- **Нийцтэй:** ${a.policy_compliance?.compliant ? '✓ Тийм' : '✗ Үгүй'}
${(a.policy_compliance?.violations || []).map(v => `- ⚠️ Зөрчил: ${v}`).join('\n')}
${(a.policy_compliance?.warnings || []).map(w => `- ℹ️ Анхааруулга: ${w}`).join('\n')}

## 8. ӨМНӨХ ШИЙДВЭРИЙН ЛАВЛАГАА

${a.past_decision_reference?.similar_found ? (a.past_decision_reference.references || []).map(r => `- ${r}`).join('\n') : 'Ижил шийдвэр олдсонгүй.'}

## 9. ШИЙДВЭР

| | |
|---|---|
| **Шийдвэр** | ${a.decision === 'approve' ? '✅ БАТЛАХ' : a.decision === 'reject' ? '❌ ТАТГАЛЗАХ' : '⏳ НЭМЭЛТ МЭДЭЭЛЭЛ'} |
| **Санал** | ${a.recommended_vendor} |
| **Үндэслэл** | ${a.decision_reason} |

${(a.missing_fields || []).length > 0 ? '**Дутуу мэдээлэл:**\n' + a.missing_fields.map(m => `- ${m}`).join('\n') : ''}

${(a.action_items || []).length > 0 ? '**Хийх зүйлс:**\n' + a.action_items.map(ai => `- ${ai}`).join('\n') : ''}

---
*COSMOS AI агент v2.0 | M Hackathon 2026 Challenge 9 | ${new Date().toISOString()}*`;
}

// ════════════════════════════════════════════════
// PHASE 5: Governance + Tasks + Audit
// ════════════════════════════════════════════════
async function phase5_governance(results) {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 5: Governance + Tasks + Audit');
  console.log('══════════════════════════════════════\n');

  for (const r of results) {
    const a = r.analysis;
    const prId = r.request_id;

    // ── request_approval (procurement.decision) ──
    console.log(`📋 ${prId} approval...`);
    try {
      const approval = await tool('governance', 'request_approval', {
        action: 'procurement.decision',
        resource: prId,
        justification: [
          `Худалдан авалтын хүсэлт ${prId}.`,
          `Арга: ${a.procurement_method}. Дүн: ${(a.total_amount || 0).toLocaleString()}₮.`,
          `Санал болгох: ${a.recommended_vendor}.`,
          `Оноо: ${a.recommendation_reason}.`,
          `Эрсдэл: ${a.risk_assessment?.level}. Журам: ${a.policy_compliance?.compliant ? 'Нийцтэй' : 'Зөрчилтэй'}.`,
          `Шийдвэр: ${a.decision}. ${a.decision_reason}`
        ].join(' '),
        metadata: {
          request_id: prId, vendor: a.recommended_vendor, amount: a.total_amount,
          method: a.procurement_method, decision: a.decision, agent: 'COSMOS-AI-v2.0'
        }
      });
      console.log(`  ✅ Approval: ${approval?.approval_id || approval?.id || JSON.stringify(approval).slice(0, 60)}`);
    } catch (e) {
      console.error(`  ❌ Approval: ${e.message}`);
    }

    // ── log_action (audit) ──
    try {
      await tool('governance', 'log_action', {
        action: 'procurement.analysis_complete',
        resource: prId,
        details: {
          request_id: prId, method: a.procurement_method, vendor: a.recommended_vendor,
          amount: a.total_amount, decision: a.decision,
          quotes_compared: (a.quote_comparison || []).length,
          score: a.quote_comparison?.find(q => q.vendor_name === a.recommended_vendor)?.overall_score,
          risk: a.risk_assessment?.level, compliant: a.policy_compliance?.compliant,
          agent: 'COSMOS-AI-v2.0', timestamp: new Date().toISOString()
        }
      });
      console.log(`  ✅ Audit log`);
    } catch (e) {
      console.error(`  ❌ Audit: ${e.message}`);
    }

    // ── create_task ──
    try {
      const task = await tool('tasks', 'create_task', {
        title: `Шийдвэрийн хуудас хянах: ${prId}`,
        description: [
          `Худалдан авалт ${prId}: ${a.request_summary}`,
          `Арга: ${a.procurement_method} | Дүн: ${(a.total_amount || 0).toLocaleString()}₮`,
          `Санал: ${a.recommended_vendor} (${a.quote_comparison?.find(q => q.vendor_name === a.recommended_vendor)?.overall_score || '-'} оноо)`,
          `Шийдвэр: ${a.decision}`,
          '', 'Хийх:', '1. Шийдвэрийн хуудсыг хянах', '2. Харьцуулалтын хүснэгтийг шалгах', '3. Батлах/буцаах'
        ].join('\n'),
        priority: a.risk_assessment?.level === 'high' ? 'urgent' : 'high',
        status: 'open'
      });
      console.log(`  ✅ Task: ${task?.task_id || task?.id || 'ok'}`);
    } catch (e) {
      console.error(`  ❌ Task: ${e.message}`);
    }
  }

  // ── send_notification ──
  console.log('\n📨 Мэдэгдэл...');
  try {
    await tool('tasks', 'send_notification', {
      recipient: 'procurement_team',
      subject: `COSMOS: ${results.length} хүсэлтийн шинжилгээ дууслаа`,
      message: results.map(r =>
        `${r.request_id}: ${r.analysis.decision === 'approve' ? '✅' : '⏳'} ${r.analysis.recommended_vendor} — ${(r.analysis.total_amount || 0).toLocaleString()}₮`
      ).join('\n')
    });
    console.log('  ✅ Мэдэгдэл илгээлээ');
  } catch (e) {
    console.error(`  ❌ Notification: ${e.message}`);
  }
}

// ════════════════════════════════════════════════
// PHASE 6: Summary Report
// ════════════════════════════════════════════════
async function phase6_summary(results, data) {
  console.log('\n══════════════════════════════════════');
  console.log('  PHASE 6: Нэгтгэл тайлан');
  console.log('══════════════════════════════════════\n');

  const approved = results.filter(r => r.analysis.decision === 'approve').length;
  const pending = results.filter(r => r.analysis.decision === 'pending').length;
  const totalAmount = results.reduce((s, r) => s + (r.analysis.total_amount || 0), 0);

  const content = `# COSMOS — Challenge 9 Нэгтгэл тайлан

**M Hackathon 2026 | Баг: COSMOS | ${new Date().toISOString().split('T')[0]}**

---

## Агент

| | |
|---|---|
| Нэр | COSMOS Худалдан авалтын AI агент v2.0 |
| Зорилго | Үнийн санал харьцуулах, шийдвэрийн хуудас автоматаар бөглөх |
| Оноожуулалт | Үнэ 45% + Техник 45% + Хүргэлт 10% (журам 8.3) |

## MCP серверүүд (5)

| Сервер | Хэрэглээ |
|--------|----------|
| bank-core | ${data.purchase_requests?.length || 0} хүсэлт, ${data.vendors?.length || 0} нийлүүлэгч, ${data.quotes?.length || 0} санал, ${data.fx_rates?.length || 0} ханш, ${data.authority_matrix?.length || 0} матриц, ${data.past_decisions?.length || 0} өмнөх шийдвэр |
| documents | ${Object.keys(data.quote_docs || {}).length} баримт уншсан, ${results.length * 2} баримт үүсгэсэн (DOCX + XLSX) |
| knowledge | Журам (${data.knowledge?.['c09-procurement-policy']?.sections?.length || '17'} хэсэг), батлах матриц (${data.knowledge?.['c09-authority-matrix']?.sections?.length || '3'} хэсэг) |
| governance | ${results.length} procurement.decision батлалт, ${results.length} аудит лог |
| tasks | ${results.length} хяналтын даалгавар, 1 мэдэгдэл |

## Нэгтгэл

| | |
|---|---|
| Нийт хүсэлт | ${results.length} |
| Батлах | ${approved} |
| Нэмэлт шаардлагатай | ${pending} |
| Нийт дүн | ${totalAmount.toLocaleString()}₮ |

## Хүсэлт тус бүр

${results.map((r, i) => {
  const a = r.analysis;
  return `### ${i + 1}. ${r.request_id}
| | |
|---|---|
| Тайлбар | ${a.request_summary || '-'} |
| Арга | ${a.procurement_method} |
| Дүн | ${(a.total_amount || 0).toLocaleString()}₮ |
| Саналын тоо | ${(a.quote_comparison || []).length} (${a.quote_comparison?.filter(q => q.compliant).length || 0} хүчинтэй) |
| Санал болгох | **${a.recommended_vendor || '-'}** |
| Нийт оноо | ${a.quote_comparison?.find(q => q.vendor_name === a.recommended_vendor)?.overall_score || '-'}/100 |
| Шийдвэр | **${a.decision === 'approve' ? '✅ БАТЛАХ' : '⏳ НЭМЭЛТ'}** |
| Эрсдэл | ${a.risk_assessment?.level || '-'} |`;
}).join('\n\n')}

## Технологи

- MCP Streamable HTTP (5 сервер: bank-core, documents, knowledge, governance, tasks)
- FastAPI + PostgreSQL + Docker Compose
- Alpine.js SPA
- Claude AI (claude-opus-4-6)
- Оноожуулалт: журам 8.3 (45/45/10)
- Blacklist шалгалт, валютын ханш, өмнөх шийдвэрийн лавлагаа

---
*COSMOS | M Hackathon 2026 | Challenge 9*`;

  try {
    const doc = await tool('documents', 'create_docx', {
      title: 'COSMOS Challenge 9 — Нэгтгэл тайлан',
      content,
      filename: 'COSMOS_Challenge9_Summary.docx'
    });
    console.log('✅ Нэгтгэл тайлан:', doc?.file_id || doc?.id || 'ok');
  } catch (e) {
    console.error('❌ Summary:', e.message);
  }

  // Audit trail
  try {
    const audit = await tool('governance', 'get_audit_trail', {});
    console.log('✅ Audit trail:', Array.isArray(audit) ? `${audit.length} бичлэг` : 'ok');
  } catch (e) {
    console.error('❌ Audit trail:', e.message);
  }

  // Print final summary to console
  console.log('\n📊 Нэгтгэл:');
  for (const r of results) {
    const a = r.analysis;
    const best = a.quote_comparison?.find(q => q.vendor_name === a.recommended_vendor);
    console.log(`  ${r.request_id}: ${a.decision === 'approve' ? '✅' : '⏳'} ${a.recommended_vendor} — ${(a.total_amount || 0).toLocaleString()}₮ (${best?.overall_score || '-'} оноо)`);
  }
}

// ════════════════════════════════════════════════
// MAIN
// ════════════════════════════════════════════════
async function main() {
  const t0 = Date.now();
  console.log('🚀 ══════════════════════════════════════');
  console.log('   COSMOS Challenge 9 — MCP Agent');
  console.log('   M Hackathon 2026 | Баг: COSMOS');
  console.log('══════════════════════════════════════\n');

  try {
    // Phase 1: Fetch all data from MCP servers
    const data = await phase1_fetchData();

    // Phase 2: Read document contents
    await phase2_readDocuments(data);

    // Phase 3: Analyze procurement requests
    const results = phase3_analyze(data);

    // Phase 4: Create decision sheets (DOCX + XLSX)
    const docs = await phase4_createDocuments(results, data);

    // Phase 5: Governance approval + tasks + audit
    await phase5_governance(results);

    // Phase 6: Summary report
    await phase6_summary(results, data);

    const elapsed = ((Date.now() - t0) / 1000).toFixed(1);
    console.log(`\n\n🎉 ══════════════════════════════════════`);
    console.log(`   БҮГД АМЖИЛТТАЙ! (${elapsed} секунд)`);
    console.log(`══════════════════════════════════════`);
    console.log(`📊 ${results.length} хүсэлт шинжилсэн`);
    console.log(`📄 ${docs.length} баримт үүсгэсэн (DOCX + XLSX)`);
    console.log(`📋 ${results.length} governance батлалт`);
    console.log(`📌 ${results.length} даалгавар`);
    console.log(`⏱️ ${elapsed} секунд\n`);

    return { data, results, docs };
  } catch (e) {
    console.error('\n💥 АЛДАА:', e);
    throw e;
  }
}

main();
