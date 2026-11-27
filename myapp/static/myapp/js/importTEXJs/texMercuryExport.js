(function (root) {
  'use strict';
  const str = v => String(v ?? '').trim();
  function keyBase(value) {
    const words = str(value).normalize('NFKD').replace(/[\u0300-\u036f]/g, '').match(/[A-Za-z0-9]+/g) || ['field'];
    let key = words[0].toLowerCase() + words.slice(1).map(w => w[0].toUpperCase() + w.slice(1).toLowerCase()).join('');
    return /^[a-z]/.test(key) ? key : 'field' + key;
  }
  function convertGenericToMercury(snapshot, config = {}) {
    if (!snapshot || !Array.isArray(snapshot.controls) || !snapshot.controls.length) throw new Error('No generic controls available. Load a TEX template first.');
    const warnings = [];
    const information = [];
    const info = (label, message) => information.push({ label, message });
    const mappings = Array.isArray(snapshot.terminology?.readToSnomed) ? snapshot.terminology.readToSnomed : [];
    const used = new Set();
    const warn = (label, message) => warnings.push({ label, message });
    function unique(label) {
      const base = keyBase(label); let key = base, n = 2;
      while (used.has(key)) key = base + n++;
      used.add(key); return key;
    }
    const title = str(snapshot.title || snapshot.texName || 'Imported TEX').replace(/\.tex$/i, '');
    const name = title.replace(/_/g, ' ');
    const familyKey = keyBase(title);
    const family = { id: familyKey[0].toUpperCase() + familyKey.slice(1), name, description: 'Converted from ' + str(snapshot.texName || title), mistCategory: str(config.mistCategory) || 'Unclassified' };
    if (config.encounterType) family.encounterType = config.encounterType;
    if (!config.mistCategory) warn(name, 'Provisional MIST category: Unclassified. Review before release.');
    info(name, 'Live DOM defaults omitted intentionally.');
    warn(name, 'Draft only: conditions, clinical code semantics, access and calculations require review.');
    function convert(c) {
      const label = str(c.label) || 'Field';
      const d = c.data || {};
      if (c.kind === 'compound') {
        warn(label, 'Compound expanded into separate fields; relationships and clinical code placement require review.');
        if (!Array.isArray(d.parts) || !d.parts.length) { warn(label, 'Empty compound omitted.'); return []; }
        return d.parts.flatMap(p => convert({kind: p.subKind === 'yesno' ? 'radio' : p.subKind, label: p.label || label, tooltip: c.tooltip || (d.entries || []).map(e => [e.code,e.label,e.autoText].filter(Boolean).join(' — ')).join('\n'), data: p, flags: {required: p.required}, fromCompound: true}));
      }
      const f = { key: unique(label), label, type: 'Text', dataType: 'String' };
      if (str(c.tooltip)) f.description = str(c.tooltip);
      if (c.flags?.required) f.required = true;
      if (/^Last Entry for\b/i.test(label)) { f.type = 'Notice'; f.summary = false; delete f.required; warn(label, 'Historical lookup represented as static notice, not a data-entry field.'); return [f]; }
      switch (c.kind) {
        case 'text': break;
        case 'textarea': f.multiLine = true; break;
        case 'number': f.type = f.dataType = 'Decimal'; if (str(d.unit)) f.suffix = str(d.unit); break;
        case 'date': f.type = f.dataType = 'Date'; break;
        case 'checkbox': f.type = 'Switch'; f.dataType = 'Boolean'; if (f.required) { delete f.required; warn(label, 'Required checkbox semantics need review; requirement not transferred.'); } break;
        case 'radio': case 'select-single': case 'select-multi': {
          const values = []; const seen = new Set();
          for (const o of Array.isArray(d.options) ? d.options : []) {
            const value = String(o.value ?? '');
            if (!value.trim() || seen.has(value)) { warn(label, 'Empty or duplicate option omitted.'); continue; }
            seen.add(value); values.push({value, label: str(o.label) || value});
          }
          if (!values.length) { warn(label, 'Selection without usable options omitted.'); return []; }
          const yesNo = c.kind === 'radio' && values.length === 2 && values.some(o => o.label.toLowerCase() === 'yes') && values.some(o => o.label.toLowerCase() === 'no');
          if (yesNo) {
            f.type = 'YesNo'; f.dataType = 'Boolean';
            const sourceTerms = new Map();
            for (const line of str(c.tooltip).split(/\r?\n/)) {
              const m = line.match(/^([^=]+?)\s*=\s*(.+)$/);
              if (!m) continue;
              const code = str(m[1]);
              if (!sourceTerms.has(code)) sourceTerms.set(code, new Set());
              sourceTerms.get(code).add(str(m[2]));
            }
            // Keep source answer identifiers even when no terminology mapping exists.
            f.description = [f.description, ...values.map(o => o.label + ' source identifier: ' + o.value)].filter(Boolean).join('\n');
            const resolved = {};
            for (const option of values) {
              const property = option.label.toLowerCase() === 'yes' ? 'yesCode' : 'noCode';
              const terms = sourceTerms.get(option.value);
              if (!terms) {
                if (sourceTerms.size || c.flags?.readcodeDerived) warn(label, option.label + ': no explicit source code association; left uncoded.');
                continue;
              }
              const candidates = mappings.filter(m => m.readCode === option.value);
              const ids = [...new Set(candidates.map(m => str(m.conceptId)))];
              if (terms.size === 1 && ids.length === 1 && /^[0-9]{6,18}$/.test(ids[0]) && candidates.every(m => ['INT','UK'].includes(m.source))) {
                resolved[property] = {system:'http://snomed.info/sct',code:ids[0],display:[...terms][0]};
              } else {
                warn(label, option.label + ' (' + option.value + '): no unambiguous supported SNOMED mapping; retained uncoded.');
              }
            }
            if (resolved.yesCode && resolved.noCode && resolved.yesCode.code === resolved.noCode.code) {
              warn(label, 'Yes and No map to the same SNOMED concept; both codes omitted pending clinical review.');
            } else {
              Object.assign(f, resolved);
              for (const [property, code] of Object.entries(resolved)) info(label, property + ' mapped to ' + code.code + '; display is source term, not verified SNOMED term.');
            }
            info(label, 'Yes/No converted to Boolean; source identifiers retained and default omitted. Confirm Mercury supports unanswered state.');
          }
          else {
            // Match only options explicitly associated with a source Read code.
            const readCodes = new Set(str(c.tooltip).split(/\r?\n/).map(line => line.match(/^([^=]+?)\s*=\s*(.+)$/)).filter(Boolean).map(m => str(m[1])));
            for (const option of values) {
              if (!readCodes.has(option.value)) continue;
              const candidates = mappings.filter(m => m.readCode === option.value);
              const ids = [...new Set(candidates.map(m => str(m.conceptId)))];
              if (ids.length === 1 && /^[0-9]{6,18}$/.test(ids[0]) && candidates.every(m => ['INT','UK'].includes(m.source))) {
                option.codedText = {system:'http://snomed.info/sct',code:ids[0],display:option.label};
                info(label, 'Mapped option Read ' + option.value + ' to SNOMED CT ' + ids[0] + '; display is source label, not verified SNOMED term.');
              } else {
                warn(label, 'Option ' + option.value + ' (' + option.label + '): no unambiguous supported SNOMED mapping; retained uncoded.');
              }
            }
            if (readCodes.size && !values.some(o => readCodes.has(o.value))) warn(label, 'No option values match the source Read codes.');
            f.type = c.kind === 'radio' ? 'SingleSegment' : c.kind === 'select-multi' ? 'MultiSelect' : 'SingleSelect'; f.options = {isOpen:false,label:f.key,values}; f.dataType = f.options; if (c.kind === 'select-multi') f.isList = true; }
          break;
        }
        case 'label': case 'link': f.type = 'Notice'; f.summary = false; delete f.required; if (c.kind === 'link') { f.description = [f.description, str(d.href)].filter(Boolean).join('\n'); warn(label, 'Link converted to static text.'); } break;
        default: warn(label, 'Unsupported control omitted: ' + c.kind); return [];
      }
      // Only simple numeric Read-code controls are eligible in phase 2a.
      // A question code is audit metadata, not an observation-generation rule.
      if (f.description) {
        const lines = f.description.split(/\r?\n/);
        const match = lines.length === 1 && lines[0].match(/^([^=]+?)\s*=\s*(.+)$/);
        if (c.kind === 'number' && c.flags?.readcodeDerived && !c.fromCompound && match && str(match[2]) === label) {
          const readCode = str(match[1]);
          const candidates = mappings.filter(m => m.readCode === readCode);
          const ids = [...new Set(candidates.map(m => str(m.conceptId)))];
          if (ids.length === 1 && /^[0-9]{6,18}$/.test(ids[0]) && candidates.every(m => ['INT','UK'].includes(m.source))) {
            f.code = { system: 'http://snomed.info/sct', code: ids[0], display: label };
            info(label, 'Mapped Read ' + readCode + ' to SNOMED CT ' + ids[0] + '; display is source Read label, not verified SNOMED term.');
          } else {
            warn(label, 'No unambiguous supported SNOMED mapping for Read ' + readCode + '.');
          }
        } else if (f.type === 'YesNo') {
          // Answer-specific diagnostics already emitted above.
        } else if (f.options && f.options.values.some(o => o.codedText)) {
          info(label, 'Source tooltip retained; auto-entered text and option coding semantics require review.');
        } else {
          warn(label, 'Source tooltip retained; clinical code placement and auto-entered text require review.');
        }
      }
      return [f];
    }
    const fields = snapshot.controls.flatMap(convert);
    if (!fields.length) throw new Error('No supported fields were generated.');
    return { template: {family, versions:[{version:1,status:'Draft',steps:[{key:'main',title:name,fields}]}]}, warnings, information };
  }
  root.convertGenericToMercury = convertGenericToMercury;
  if (typeof module !== 'undefined' && module.exports) module.exports = convertGenericToMercury;
  if (typeof document === 'undefined') return;
  function downloadJSON(filename, obj) {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)],{type:'application/json'})); a.download = filename; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); },100);
  }
  function init() {
    const mount = document.getElementById('export-buttons-mount');
    if (!mount || document.getElementById('export-mercury-json')) return;
    const btn = document.createElement('button'); btn.id='export-mercury-json'; btn.type='button'; btn.textContent='→ Mercury JSON'; btn.title='Export draft Mercury template';
    Object.assign(btn.style,{marginLeft:'5px',padding:'6px 10px',fontSize:'12px',border:'1px solid #888',borderRadius:'4px',background:'#f5f5f5',cursor:'pointer'});
    btn.addEventListener('mouseenter',()=>btn.style.background='#eaeaea'); btn.addEventListener('mouseleave',()=>btn.style.background='#f5f5f5');
    btn.addEventListener('click',async()=>{
      btn.disabled=true;
      try {
        const snapshot=root.getGenericSnapshot(); const result=convertGenericToMercury(snapshot);
        console.table(result.warnings);
        console.table(result.information);
        if (!root.validateMercuryTemplate) throw new Error('Mercury validator is not loaded.');
        const validation=await root.validateMercuryTemplate(result.template);
        if (!validation.valid) { console.error(validation.errors); throw new Error('Mercury validation failed. See browser console.'); }
        console.info('Mercury schema validation passed.',result.template);
        if (!root.confirm('Draft generated with '+result.warnings.length+' conversion warnings. See browser console. Download draft JSON?')) return;
        const filename=str(snapshot.title || 'Imported_TEX').replace(/[^A-Za-z0-9_-]+/g,'_');
        downloadJSON(filename+'_mercury_GENERIC.json',result.template);
      } catch(e) { console.error(e); root.alert(e.message); } finally { btn.disabled=false; }
    });
    mount.appendChild(btn);
  }
  if (document.readyState==='loading') document.addEventListener('DOMContentLoaded',init); else init();
})(typeof window !== 'undefined' ? window : globalThis);
