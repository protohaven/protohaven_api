@php
  $ph_page = $page ?? null;
  $ph_book_slug = toolTagsBookSlug($ph_page, $book ?? null);
  $ph_state = toolTagsStateFromTags($ph_page ? ($ph_page->tags ?? []) : []);
  $ph_levels = toolTagsDefaultLevels();
  if ($ph_state["maint_level"] !== "" && !in_array($ph_state["maint_level"], $ph_levels, true)) {
    $ph_levels[] = $ph_state["maint_level"];
  }
@endphp

{{--
  Maintenance automation and tool association editors. The buttons/panels are
  moved into BookStack's editor toolbox by the script below before the toolbox
  component initializes, and hidden `tags[...]` inputs keep the values in the
  page edit form so they're saved with the page.
--}}
<div id="ph-tool-tags-source" style="display:none"
     data-ph-options-url="{{ url('/tool_tags/options') }}"
     data-ph-book-slug="{{ $ph_book_slug }}">
  <button type="button" refs="editor-toolbox@tab-button" data-tab="ph-maintenance"
          title="Maintenance Automation" aria-label="Maintenance Automation">@icon('spanner')</button>
  <button type="button" refs="editor-toolbox@tab-button" data-tab="ph-tools"
          title="Tool Association" aria-label="Tool Association">@icon('tools')</button>

  <div refs="editor-toolbox@tab-content" data-tab-content="ph-maintenance"
       class="toolbox-tab-content ph-tool-tab" style="display:none">
    <h4>Maintenance Automation</h4>
    <div class="px-l ph-tool-panel">
      <p class="text-muted small">
        Values here are saved as <code>maint_*</code> page tags and scheduled into Asana as a
        recurring maintenance task. Adding any <code>maint_*</code> tag also enrolls this page
        in the wiki approval process (1 approval needed).
      </p>

      <div class="ph-field">
        <label for="ph-maint-task">Task <code>maint_task</code></label>
        <input id="ph-maint-task" type="text" data-ph-maint-field="maint_task"
               value="{{ $ph_state['maint_task'] }}"
               placeholder="e.g. Clean and lubricate the chuck" autocomplete="off">
      </div>

      <div class="ph-field">
        <label for="ph-maint-level">Level <code>maint_level</code></label>
        <select id="ph-maint-level" data-ph-maint-field="maint_level">
          <option value="">Not set</option>
          @foreach ($ph_levels as $ph_level)
            <option value="{{ $ph_level }}" @if ($ph_state['maint_level'] === $ph_level) selected @endif>{{ ucfirst(str_replace('_', ' ', $ph_level)) }}</option>
          @endforeach
        </select>
      </div>

      <div class="ph-field">
        <label for="ph-maint-section">Asana section <code>maint_asana_section</code></label>
        <select id="ph-maint-section" data-ph-maint-field="maint_asana_section">
          <option value="">No section</option>
          @if ($ph_state['maint_asana_section'] !== '')
            <option value="{{ $ph_state['maint_asana_section'] }}" selected>{{ $ph_state['maint_asana_section'] }}</option>
          @endif
        </select>
        <p class="text-muted small" data-ph-maint-options-status></p>
      </div>

      <div class="ph-field">
        <label for="ph-maint-freq">Frequency (days) <code>maint_freq_days</code></label>
        <input id="ph-maint-freq" type="text" inputmode="numeric" pattern="[0-9]*"
               data-ph-maint-field="maint_freq_days" value="{{ $ph_state['maint_freq_days'] }}"
               placeholder="e.g. 30" autocomplete="off">
        <p class="text-muted small">Whole number of days between tasks; non-numeric characters are removed.</p>
      </div>

      <div class="ph-field">
        <label for="ph-maint-ref">Reference <code>maint_ref</code></label>
        <div class="ph-inline">
          <input id="ph-maint-ref" type="text" data-ph-maint-field="maint_ref"
                 value="{{ $ph_state['maint_ref'] }}" readonly>
          <button type="button" class="text-button" data-ph-maint-regenerate>Regenerate</button>
          <button type="button" class="text-button text-neg" data-ph-maint-clear>Clear</button>
        </div>
        <p class="text-muted small">Auto-generated identifier used to match the Asana task. Regenerating starts a new task.</p>
      </div>

      <div class="ph-maint-status text-small" data-ph-maint-status></div>
      <div data-ph-tag-sink></div>
    </div>
  </div>

  <div refs="editor-toolbox@tab-content" data-tab-content="ph-tools"
       class="toolbox-tab-content ph-tool-tab" style="display:none">
    <h4>Tool Association</h4>
    <div class="px-l ph-tool-panel">
      <p class="text-muted small">
        Associate this page with tools by setting <code>tool_code</code> tags. These codes power
        tool clearance and tutorial lookups.
      </p>

      <div class="ph-tool-chips" data-ph-tool-chips></div>
      <input type="text" class="ph-tool-filter" data-ph-tool-filter
             placeholder="Filter tools by name, code or area" aria-label="Filter tools" autocomplete="off">
      <div class="ph-tool-list" data-ph-tool-list role="group" aria-label="Tools"></div>
      <div class="ph-tool-status text-small" data-ph-tool-status></div>
      <div data-ph-tag-sink></div>
    </div>
  </div>
</div>

<script type="application/json" id="ph-tool-tags-state">{!! json_encode($ph_state, JSON_HEX_TAG | JSON_HEX_APOS | JSON_HEX_AMP | JSON_HEX_QUOT) !!}</script>

<style>
  .ph-tool-tab .ph-tool-panel { padding-bottom: 16px; }
  .ph-tool-tab .ph-field { margin: 12px 0; }
  .ph-tool-tab .ph-field > label { display: block; font-weight: bold; margin-bottom: 4px; }
  .ph-tool-tab .ph-field code { font-size: 0.85em; font-weight: normal; opacity: 0.7; }
  .ph-tool-tab input[type="text"],
  .ph-tool-tab select { width: 100%; box-sizing: border-box; }
  .ph-tool-tab input[readonly] { opacity: 0.75; }
  .ph-tool-tab .ph-inline { display: flex; gap: 6px; align-items: center; }
  .ph-tool-tab .ph-inline input { flex: 1; min-width: 0; }
  .ph-tool-tab .ph-inline .text-button { white-space: nowrap; }
  .ph-tool-tab .ph-inline .text-button[disabled] { opacity: 0.4; cursor: default; }
  .ph-maint-status, .ph-tool-status { margin-top: 8px; min-height: 1.2em; }
  .ph-tool-chips { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; min-height: 1.4em; }
  .ph-tool-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 6px;
    border-radius: 999px;
    background-color: var(--color-primary-light);
    color: var(--color-primary);
    font-size: 12px;
  }
  .ph-tool-chip-remove {
    padding: 0 2px;
    border: 0;
    background: transparent;
    color: inherit;
    font-size: 14px;
    line-height: 1;
    cursor: pointer;
  }
  .ph-tool-filter { margin-bottom: 6px; }
  .ph-tool-list {
    max-height: 220px;
    overflow-y: auto;
    border: 1px solid #ddd;
    border-radius: 4px;
  }
  html.dark-mode .ph-tool-list { border-color: #444; }
  .ph-tool-option {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 5px 8px;
    border-bottom: 1px solid #eee;
    cursor: pointer;
  }
  html.dark-mode .ph-tool-option { border-bottom-color: #333; }
  .ph-tool-option:last-child { border-bottom: 0; }
  .ph-tool-option:hover { background-color: var(--color-primary-light); }
  .ph-tool-option input { margin-top: 2px; }
  .ph-tool-option-text { display: flex; flex-direction: column; }
  .ph-tool-option-name { font-size: 13px; }
  .ph-tool-option-meta { font-size: 11px; opacity: 0.7; }
  .ph-tool-empty { padding: 8px; font-size: 12px; opacity: 0.7; }
  .ph-managed-note { margin-bottom: 8px; }
</style>

<script nonce="{{ $cspNonce ?? '' }}">
  (function () {
    'use strict';

    const source = document.getElementById('ph-tool-tags-source');
    const toolbox = document.querySelector('[component="editor-toolbox"]');
    if (!source || !toolbox) return;

    const tabsInner = toolbox.querySelector('.tabs-inner');
    const tagsTabButton = tabsInner ? tabsInner.querySelector('[data-tab="tags"]') : null;
    const optionsUrl = source.getAttribute('data-ph-options-url') || '/tool_tags/options';
    const bookSlug = String(source.getAttribute('data-ph-book-slug') || '').trim().toLowerCase();
    const buttons = Array.prototype.slice.call(source.querySelectorAll('[refs="editor-toolbox@tab-button"]'));
    const panels = Array.prototype.slice.call(source.querySelectorAll('[refs="editor-toolbox@tab-content"]'));
    // The maintenance tab is only shown once the maintenance book list confirms
    // this page belongs to one of them (see setMaintenanceAvailable below).
    const maintButton = source.querySelector('[refs="editor-toolbox@tab-button"][data-tab="ph-maintenance"]');
    if (maintButton) maintButton.style.display = 'none';

    let anchor = tagsTabButton;
    for (const button of buttons) {
      if (anchor && anchor.parentNode && anchor.parentNode === tabsInner) {
        anchor.parentNode.insertBefore(button, anchor.nextSibling);
        anchor = button;
      } else if (tabsInner) {
        tabsInner.appendChild(button);
      }
    }
    for (const panel of panels) toolbox.appendChild(panel);
    source.remove();

    let state = {
      maint_task: '', maint_ref: '', maint_level: '', maint_freq_days: '',
      maint_asana_section: '', tool_codes: []
    };
    const stateEl = document.getElementById('ph-tool-tags-state');
    if (stateEl) {
      try {
        const parsed = JSON.parse(stateEl.textContent || '{}');
        if (parsed && typeof parsed === 'object') state = Object.assign(state, parsed);
      } catch (e) {
        // Fall back to defaults if the embedded state can't be parsed.
      }
    }
    if (!Array.isArray(state.tool_codes)) state.tool_codes = [];

    const maintPanel = document.querySelector('.toolbox-tab-content[data-tab-content="ph-maintenance"]');
    const toolPanel = document.querySelector('.toolbox-tab-content[data-tab-content="ph-tools"]');
    if (!maintPanel || !toolPanel) return;

    function maintField(name) {
      return maintPanel.querySelector('[data-ph-maint-field="' + name + '"]');
    }
    const taskEl = maintField('maint_task');
    const levelEl = maintField('maint_level');
    const sectionEl = maintField('maint_asana_section');
    const freqEl = maintField('maint_freq_days');
    const refEl = maintField('maint_ref');
    if (!taskEl || !levelEl || !sectionEl || !freqEl || !refEl) return;

    const maintSink = maintPanel.querySelector('[data-ph-tag-sink]');
    const maintStatusEl = maintPanel.querySelector('[data-ph-maint-status]');
    const maintOptionsStatusEl = maintPanel.querySelector('[data-ph-maint-options-status]');
    const regenBtn = maintPanel.querySelector('[data-ph-maint-regenerate]');
    const clearBtn = maintPanel.querySelector('[data-ph-maint-clear]');

    const toolSink = toolPanel.querySelector('[data-ph-tag-sink]');
    const chipsEl = toolPanel.querySelector('[data-ph-tool-chips]');
    const filterEl = toolPanel.querySelector('[data-ph-tool-filter]');
    const listEl = toolPanel.querySelector('[data-ph-tool-list]');
    const toolStatusEl = toolPanel.querySelector('[data-ph-tool-status]');

    // Tags owned by these tabs. The Page Tags tab should not also submit them.
    const MAINT_MANAGED = {
      maint_task: true, maint_ref: true, maint_level: true,
      maint_freq_days: true, maint_asana_section: true
    };
    const TOOL_MANAGED = { tool_code: true };
    // Maintenance automation is only editable for pages in a maintenance book;
    // elsewhere any stray maint_* tags stay editable in the generic Page Tags tab.
    let maintenanceAvailable = false;

    function isManagedTag(name) {
      if (TOOL_MANAGED[name]) return true;
      return maintenanceAvailable && !!MAINT_MANAGED[name];
    }

    function tagManagerEl() {
      return document.querySelector('.tags[components~="tag-manager"]') ||
        document.querySelector('.toolbox-tab-content[data-tab-content="tags"] .tags');
    }

    function stripManagedTagRows() {
      const tm = tagManagerEl();
      if (!tm) return;
      const rows = tm.querySelectorAll('.card:not(.hidden)');
      for (const row of rows) {
        const input = row.querySelector('input[name$="[name]"]');
        if (input && isManagedTag(String(input.value || '').trim().toLowerCase())) {
          row.remove();
        }
      }
    }

    function addManagedTagNote() {
      const tagsContent = document.querySelector('.toolbox-tab-content[data-tab-content="tags"] .px-l');
      if (!tagsContent) return;
      const text = maintenanceAvailable ?
        'Maintenance (maint_*) and tool association (tool_code) tags are managed from ' +
        'the Maintenance Automation and Tool Association tabs.' :
        'Tool association (tool_code) tags are managed from the Tool Association tab.';
      let note = tagsContent.querySelector('.ph-managed-note');
      if (note) {
        note.textContent = text;
        return;
      }
      note = document.createElement('p');
      note.className = 'text-muted small ph-managed-note';
      note.textContent = text;
      tagsContent.insertBefore(note, tagsContent.firstChild);
    }

    function watchTagManager(event) {
      const target = event.target;
      if (!target || !target.matches || !target.matches('input[name$="[name]"]')) return;
      const tm = tagManagerEl();
      if (!tm || !tm.contains(target)) return;
      if (!isManagedTag(String(target.value || '').trim().toLowerCase())) return;
      const row = target.closest('.card');
      if (row && !row.classList.contains('hidden')) row.remove();
    }

    function addHiddenTag(sink, key, name, value) {
      if (!sink) return;
      const nameInput = document.createElement('input');
      nameInput.type = 'hidden';
      nameInput.name = 'tags[' + key + '][name]';
      nameInput.value = name;
      const valueInput = document.createElement('input');
      valueInput.type = 'hidden';
      valueInput.name = 'tags[' + key + '][value]';
      valueInput.value = value;
      sink.appendChild(nameInput);
      sink.appendChild(valueInput);
    }

    function generateMaintRef() {
      try {
        if (window.crypto && window.crypto.getRandomValues) {
          const bytes = new Uint8Array(6);
          window.crypto.getRandomValues(bytes);
          let out = '';
          for (let i = 0; i < bytes.length; i++) {
            out += bytes[i].toString(16).padStart(2, '0');
          }
          return out;
        }
      } catch (e) {
        // Fall through to Math.random below.
      }
      return Math.random().toString(16).slice(2, 14).padEnd(12, '0');
    }

    function maintValue(el) {
      return String(el.value || '').trim();
    }

    function rebuildMaintHidden() {
      if (!maintSink) return;
      maintSink.innerHTML = '';
      if (!maintenanceAvailable) return;
      const entries = [
        ['maint_task', maintValue(taskEl)],
        ['maint_level', maintValue(levelEl)],
        ['maint_asana_section', maintValue(sectionEl)],
        ['maint_freq_days', maintValue(freqEl)],
        ['maint_ref', maintValue(refEl)]
      ];
      for (const entry of entries) {
        if (entry[1] !== '') addHiddenTag(maintSink, 'ph_' + entry[0], entry[0], entry[1]);
      }
    }

    function renderMaintStatus() {
      if (!maintStatusEl) return;
      const task = maintValue(taskEl);
      const level = maintValue(levelEl);
      const section = maintValue(sectionEl);
      const freq = maintValue(freqEl);
      const ref = maintValue(refEl);
      const any = task !== '' || level !== '' || section !== '' || freq !== '' || ref !== '';
      maintStatusEl.classList.remove('text-muted', 'text-warn', 'text-pos');
      if (!any) {
        maintStatusEl.classList.add('text-muted');
        maintStatusEl.textContent = 'No maintenance automation is configured for this page.';
        return;
      }
      const missing = [];
      if (task === '') missing.push('Task');
      if (level === '') missing.push('Level');
      if (freq === '') missing.push('Frequency (days)');
      if (missing.length > 0) {
        maintStatusEl.classList.add('text-warn');
        maintStatusEl.textContent = 'Missing required value(s): ' + missing.join(', ') +
          '. The maintenance automation reports an error for incomplete configs on approved pages.';
        return;
      }
      maintStatusEl.classList.add('text-pos');
      maintStatusEl.textContent = 'Ready: every ' + freq + ' day(s)' + (section ? ' in ' + section : '') +
        ' (ref ' + (ref || 'not generated') + '). Save the page to apply.';
    }

    function syncMaintenance() {
      const digits = String(freqEl.value || '').replace(/[^0-9]/g, '');
      if (freqEl.value !== digits) freqEl.value = digits;
      const anyConfig = [taskEl, levelEl, sectionEl, freqEl].some(function (el) {
        return maintValue(el) !== '';
      });
      if (maintenanceAvailable && anyConfig && maintValue(refEl) === '') {
        refEl.value = generateMaintRef();
      }
      if (regenBtn) {
        regenBtn.disabled = !anyConfig;
        regenBtn.title = anyConfig ? 'Generate a new reference (starts a new Asana task)' :
          'Fill in the other fields first; a reference is generated automatically';
      }
      rebuildMaintHidden();
      renderMaintStatus();
    }

    function setMaintenanceAvailable(enabled) {
      enabled = !!enabled;
      if (enabled === maintenanceAvailable) return;
      maintenanceAvailable = enabled;
      if (maintButton) maintButton.style.display = enabled ? '' : 'none';
      stripManagedTagRows();
      addManagedTagNote();
      syncMaintenance();
    }

    [taskEl, levelEl, sectionEl].forEach(function (el) {
      el.addEventListener('input', syncMaintenance);
      el.addEventListener('change', syncMaintenance);
    });
    freqEl.addEventListener('input', syncMaintenance);
    freqEl.addEventListener('change', syncMaintenance);
    freqEl.addEventListener('blur', function () {
      const digits = String(freqEl.value || '').replace(/[^0-9]/g, '');
      if (digits === '') {
        freqEl.value = '';
      } else {
        freqEl.value = String(Math.max(1, parseInt(digits, 10)));
      }
      syncMaintenance();
    });
    if (regenBtn) {
      regenBtn.addEventListener('click', function () {
        refEl.value = generateMaintRef();
        syncMaintenance();
      });
    }
    if (clearBtn) {
      clearBtn.addEventListener('click', function () {
        taskEl.value = '';
        levelEl.value = '';
        sectionEl.value = '';
        freqEl.value = '';
        refEl.value = '';
        syncMaintenance();
      });
    }

    // --- Tool association ---
    let availableTools = [];
    let toolsByCode = new Map();
    let selectedCodes = [];
    let optionsRequested = false;
    let optionsLoading = false;
    let optionsApplied = false;
    let optionsError = null;
    let lastSectionCount = 0;
    let lastTotalCount = 0;
    let lastMatchCount = 0;

    function normalizeSelected(codes) {
      const seen = new Set();
      const result = [];
      for (const raw of codes || []) {
        const code = String(raw || '').trim();
        if (code === '') continue;
        const tool = toolsByCode.get(code.toLowerCase());
        const value = tool ? tool.code : code;
        const key = value.toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        result.push(value);
      }
      return result;
    }

    function rebuildToolHidden() {
      if (toolSink) toolSink.innerHTML = '';
      selectedCodes.forEach(function (code, index) {
        addHiddenTag(toolSink, 'ph_tool_code_' + index, 'tool_code', code);
      });
    }

    function toolLabel(code) {
      const tool = toolsByCode.get(String(code).toLowerCase());
      if (tool && tool.name) return tool.name + ' (' + code + ')';
      return code;
    }

    function renderToolChips() {
      if (!chipsEl) return;
      chipsEl.innerHTML = '';
      if (selectedCodes.length === 0) {
        const empty = document.createElement('span');
        empty.className = 'text-muted small';
        empty.textContent = 'No tools associated yet.';
        chipsEl.appendChild(empty);
        return;
      }
      selectedCodes.forEach(function (code) {
        const chip = document.createElement('span');
        chip.className = 'ph-tool-chip';
        const label = document.createElement('span');
        label.textContent = toolLabel(code);
        chip.appendChild(label);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'ph-tool-chip-remove';
        remove.setAttribute('aria-label', 'Remove ' + code);
        remove.title = 'Remove ' + code;
        remove.textContent = '\u00d7';
        remove.addEventListener('click', function () {
          setSelected(code, false, true);
        });
        chip.appendChild(remove);
        chipsEl.appendChild(chip);
      });
    }

    function renderToolStatus() {
      if (!toolStatusEl) return;
      toolStatusEl.classList.remove('text-muted', 'text-warn', 'text-neg', 'text-pos');
      toolStatusEl.textContent = '';
      if (optionsLoading) {
        toolStatusEl.classList.add('text-muted');
        toolStatusEl.textContent = 'Loading tools\u2026';
        return;
      }
      if (optionsError) {
        toolStatusEl.classList.add('text-warn');
        toolStatusEl.textContent = optionsError + ' ';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'text-button';
        retry.textContent = 'Retry';
        retry.addEventListener('click', function () {
          ensureOptions(true);
        });
        toolStatusEl.appendChild(retry);
        return;
      }
      toolStatusEl.classList.add('text-muted');
      let msg = selectedCodes.length + ' tool(s) selected';
      if (lastTotalCount > 0) {
        msg += ' \u00b7 showing ' + lastMatchCount + ' of ' + lastTotalCount;
      }
      toolStatusEl.textContent = msg;
    }

    function renderToolList() {
      if (!listEl) return;
      listEl.innerHTML = '';
      const rawFilter = filterEl ? String(filterEl.value || '').trim().toLowerCase() : '';
      const terms = rawFilter === '' ? [] : rawFilter.split(/\s+/);
      const selectedSet = new Set(selectedCodes.map(function (c) {
        return c.toLowerCase();
      }));

      const entries = availableTools.slice();
      selectedCodes.forEach(function (code) {
        if (!toolsByCode.has(code.toLowerCase())) {
          entries.push({ code: code, name: '', area: '', unknown: true });
        }
      });
      entries.sort(function (a, b) {
        const an = String(a.name || a.code).toLowerCase();
        const bn = String(b.name || b.code).toLowerCase();
        if (an < bn) return -1;
        if (an > bn) return 1;
        const ac = String(a.code || '').toLowerCase();
        const bc = String(b.code || '').toLowerCase();
        if (ac < bc) return -1;
        if (ac > bc) return 1;
        return 0;
      });

      const matched = entries.filter(function (tool) {
        if (terms.length === 0) return true;
        const hay = ((tool.name || '') + ' ' + tool.code + ' ' + (tool.area || '')).toLowerCase();
        return terms.every(function (term) {
          return hay.indexOf(term) !== -1;
        });
      });
      lastTotalCount = entries.length;
      lastMatchCount = matched.length;

      if (matched.length === 0) {
        const empty = document.createElement('div');
        empty.className = 'ph-tool-empty';
        if (optionsLoading) {
          empty.textContent = 'Loading tools\u2026';
        } else if (entries.length === 0) {
          empty.textContent = 'No tools available.';
        } else {
          empty.textContent = 'No tools match your filter.';
        }
        listEl.appendChild(empty);
      }

      matched.forEach(function (tool) {
        const row = document.createElement('label');
        row.className = 'ph-tool-option';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = selectedSet.has(String(tool.code).toLowerCase());
        checkbox.addEventListener('change', function () {
          setSelected(tool.code, checkbox.checked, false);
        });
        row.appendChild(checkbox);

        const text = document.createElement('span');
        text.className = 'ph-tool-option-text';
        const nameEl = document.createElement('span');
        nameEl.className = 'ph-tool-option-name';
        nameEl.textContent = tool.name || tool.code;
        text.appendChild(nameEl);

        const metaParts = [];
        if (tool.name) metaParts.push(tool.code);
        if (tool.area) metaParts.push(tool.area);
        if (tool.unknown) metaParts.push('not in Airtable');
        if (metaParts.length > 0) {
          const metaEl = document.createElement('span');
          metaEl.className = 'ph-tool-option-meta';
          metaEl.textContent = metaParts.join(' \u00b7 ');
          text.appendChild(metaEl);
        }
        row.appendChild(text);
        listEl.appendChild(row);
      });

      renderToolStatus();
    }

    function setSelected(code, selected, refreshList) {
      const lower = String(code || '').toLowerCase();
      selectedCodes = selectedCodes.filter(function (c) {
        return c.toLowerCase() !== lower;
      });
      if (selected) selectedCodes.push(code);
      selectedCodes = normalizeSelected(selectedCodes);
      rebuildToolHidden();
      renderToolChips();
      if (refreshList) {
        renderToolList();
      } else {
        renderToolStatus();
      }
    }

    function renderLevelOptions(levels) {
      const current = String(levelEl.value || '');
      const values = [''];
      (levels || []).forEach(function (level) {
        const value = String(level || '').trim();
        if (value !== '' && values.indexOf(value) === -1) values.push(value);
      });
      if (current !== '' && values.indexOf(current) === -1) values.push(current);
      levelEl.innerHTML = '';
      values.forEach(function (value) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value === '' ? 'Not set' : levelLabel(value);
        levelEl.appendChild(option);
      });
      levelEl.value = current;
    }

    function renderSectionOptions(sections) {
      const current = String(sectionEl.value || '');
      const values = [''];
      (sections || []).forEach(function (section) {
        const value = String(section || '').trim();
        if (value !== '' && values.indexOf(value) === -1) values.push(value);
      });
      if (current !== '' && values.indexOf(current) === -1) values.push(current);
      sectionEl.innerHTML = '';
      values.forEach(function (value) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value === '' ? 'No section' : value;
        sectionEl.appendChild(option);
      });
      sectionEl.value = current;
    }

    function levelLabel(value) {
      const labels = {
        tech_ready: 'Tech ready',
        training_required: 'Training required',
        admin_required: 'Admin required'
      };
      if (labels[value]) return labels[value];
      return String(value).replace(/_/g, ' ').replace(/^\w/, function (c) {
        return c.toUpperCase();
      });
    }

    function renderMaintOptionsStatus() {
      if (!maintOptionsStatusEl) return;
      maintOptionsStatusEl.classList.remove('text-muted', 'text-warn');
      if (!optionsRequested) {
        maintOptionsStatusEl.textContent = '';
        return;
      }
      if (optionsLoading) {
        maintOptionsStatusEl.classList.add('text-muted');
        maintOptionsStatusEl.textContent = 'Loading maintenance options\u2026';
        return;
      }
      if (optionsError) {
        maintOptionsStatusEl.classList.add('text-warn');
        maintOptionsStatusEl.textContent = optionsError;
        return;
      }
      maintOptionsStatusEl.classList.add('text-muted');
      if (optionsApplied && lastSectionCount === 0) {
        maintOptionsStatusEl.textContent = 'No Asana sections were returned; tasks will be added without a section.';
      } else {
        maintOptionsStatusEl.textContent = '';
      }
    }

    function ensureOptions(force) {
      if (optionsLoading) return;
      if (!force && optionsRequested && !optionsError) {
        renderMaintOptionsStatus();
        renderToolList();
        return;
      }
      optionsRequested = true;
      optionsLoading = true;
      optionsError = null;
      renderMaintOptionsStatus();
      renderToolList();
      fetch(optionsUrl, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then(function (response) {
          return response.text().then(function (text) {
            return { ok: response.ok, status: response.status, text: text };
          });
        })
        .then(function (result) {
          let data = null;
          try {
            data = JSON.parse(result.text);
          } catch (e) {
            data = null;
          }
          if (!result.ok || !data || typeof data !== 'object') {
            throw new Error('HTTP ' + result.status);
          }
          optionsLoading = false;
          optionsApplied = true;
          optionsError = data.error ? String(data.error) : null;
          const books = Array.isArray(data.books) ? data.books : [];
          setMaintenanceAvailable(bookSlug !== '' && books.some(function (book) {
            return String(book || '').trim().toLowerCase() === bookSlug;
          }));
          availableTools = Array.isArray(data.tools) ? data.tools : [];
          toolsByCode = new Map();
          availableTools.forEach(function (tool) {
            if (tool && tool.code) toolsByCode.set(String(tool.code).toLowerCase(), tool);
          });
          lastSectionCount = Array.isArray(data.sections) ? data.sections.length : 0;
          renderLevelOptions(data.levels);
          renderSectionOptions(data.sections);
          selectedCodes = normalizeSelected(selectedCodes);
          rebuildToolHidden();
          renderToolChips();
          renderToolList();
          renderMaintOptionsStatus();
        })
        .catch(function (err) {
          optionsLoading = false;
          optionsError = 'Could not load tools and maintenance options (' +
            (err && err.message ? err.message : String(err)) + ').';
          renderMaintOptionsStatus();
          renderToolChips();
          renderToolList();
        });
    }

    if (filterEl) filterEl.addEventListener('input', renderToolList);
    toolbox.addEventListener('editor-toolbox-change', function (event) {
      const detail = event && event.detail ? event.detail : {};
      if (detail.tab === 'ph-maintenance' || detail.tab === 'ph-tools') {
        ensureOptions(false);
      }
    });

    // Initial state: mirror existing tags into our hidden form inputs and
    // remove the duplicates from the generic Page Tags tab.
    selectedCodes = normalizeSelected(state.tool_codes);
    rebuildToolHidden();
    renderToolChips();
    renderToolList();
    syncMaintenance();
    stripManagedTagRows();
    addManagedTagNote();
    document.addEventListener('change', watchTagManager, true);
    document.addEventListener('input', watchTagManager, true);
    // Load options up front so the maintenance tab can be shown/hidden based on
    // the page's book before the editor toolbar is used.
    ensureOptions(false);
  })();
</script>
