/* The column selector submits the existing RefXAS QC fields. */
(() => {
    'use strict';
    const byId = id => document.getElementById(id);
    const panel = byId('column-correction-panel');
    if (!panel) return;

    const initialPreview = JSON.parse(byId('column-preview-data').textContent);
    const initial = JSON.parse(byId('qc-initial-state').textContent);
    const form = byId('verify_form');
    const submit = byId('submit-measurement');
    const apply = byId('apply-columns');
    const status = byId('correction-status');
    const scan = byId('preview-scan');
    const units = byId('preview-energy-unit');
    const method = Array.from(panel.querySelectorAll('[name="qc-import-mode"]'));
    const kind = byId('qc-measurement-kind');
    const formula = byId('qc-signal-formula');
    const sampleTab = byId('qc-sample-tab');
    const referenceTab = byId('qc-reference-tab');
    const originalPanel = byId('frank-qc-panel').outerHTML;
    const metadataFields = ['Source', 'Element', 'Edge'];
    const originalMetadata = Object.fromEntries(metadataFields.map(id => [id, byId(id).value]));
    const uploadFields = {
        energy: 'qc-energy-column', signal_a: 'qc-signal-a', signal_b: 'qc-signal-b',
        formula: 'qc-formula', scan: 'qc-scan', energy_unit: 'qc-energy-unit',
        reference_enabled: 'qc-reference-enabled', reference_a: 'qc-reference-a',
        reference_b: 'qc-reference-b', reference_formula: 'qc-reference-formula'
    };
    const signalFields = {
        sample: { a: 'signal_a', b: 'signal_b', formula: 'formula' },
        reference: { a: 'reference_a', b: 'reference_b', formula: 'reference_formula' }
    };
    let preview = initialPreview, selection, activeSignal = 'sample';
    let manual = false, confirmed = false, busy = false, columnsReady = true, manualEdge = false;
    let generation = 0, scanGeneration = 0, controller;

    function message(text, ready = false) {
        status.textContent = text;
        status.classList.toggle('ready', ready);
    }

    function hasColumn(value) {
        return value !== '' && value !== undefined && value !== null &&
            Number.isInteger(Number(value)) && Number(value) >= 0 && Number(value) < preview.labels.length;
    }

    function signalReady(signal) {
        const { a, b, formula } = signalFields[signal];
        return hasColumn(selection[a]) && (selection[formula] === 'raw' || hasColumn(selection[b]));
    }

    function canRun() {
        return columnsReady && !busy && (!manual || (hasColumn(selection.energy) && signalReady('sample') &&
            (selection.reference_enabled !== 'yes' || signalReady('reference'))));
    }

    function buttons() {
        submit.disabled = !confirmed || busy || !columnsReady;
        apply.disabled = !canRun();
        apply.textContent = busy ? 'Running QC…' : 'Run QC';
    }

    function dirty() {
        generation++;
        if (controller) controller.abort();
        busy = false;
        confirmed = false;
        byId('qc-confirmation').value = '';
        message('Run QC to update the results and confirm your selection before submitting.');
        buttons();
    }

    function setMetadata(id, value) {
        const control = byId(id);
        if (![...control.options].some(option => option.value === value)) {
            control.add(new Option(value, value));
        }
        control.value = value;
    }

    function columnName(index) {
        return hasColumn(index) ? `${Number(index) + 1}: ${preview.labels[index]}` : 'choose column';
    }

    function expression(signal) {
        const { a, b, formula } = signalFields[signal];
        const numerator = columnName(selection[a]);
        if (selection[formula] === 'raw') return numerator;
        const ratio = `${numerator} / ${columnName(selection[b])}`;
        if (selection[formula] === 'ratio') return ratio;
        return `${selection[formula] === 'negative_log_ratio' ? '−' : ''}ln(${ratio})`;
    }

    function assignmentRows() {
        const body = byId('qc-column-rows');
        const { a, b, formula } = signalFields[activeSignal];
        const direct = selection[formula] === 'raw';
        byId('qc-numerator-label').textContent = direct ? 'Absorption' : 'Numerator';
        body.replaceChildren();
        preview.labels.forEach((label, index) => {
            const row = body.insertRow();
            const name = document.createElement('th');
            name.scope = 'row';
            name.textContent = columnName(index);
            row.append(name);
            const columns = [['energy', 'Energy'], [a, direct ? 'Absorption' : 'Numerator'], [b, 'Denominator']];
            for (const [field, title] of columns) {
                const cell = row.insertCell();
                cell.dataset.assignment = '';
                const input = document.createElement('input');
                input.type = 'radio';
                input.name = 'athena-' + field;
                input.value = String(index);
                input.checked = selection[field] === input.value;
                input.disabled = !columnsReady || (field === b && direct);
                input.setAttribute('aria-label', `${title} column ${index + 1}: ${label}`);
                input.addEventListener('change', () => {
                    selection[field] = input.value;
                    dirty();
                    refreshSignals();
                });
                cell.append(input);
            }
        });
    }

    function fileContents() {
        const header = byId('qc-file-columns');
        const body = byId('qc-file-rows');
        header.replaceChildren();
        body.replaceChildren();
        const labels = header.insertRow();
        for (const [index, label] of preview.labels.entries()) {
            const cell = document.createElement('th');
            cell.scope = 'col';
            cell.textContent = `${index + 1}: ${label}`;
            labels.append(cell);
        }
        const count = Math.min(8, preview.displayed_points);
        for (let i = 0; i < count; i++) {
            const row = body.insertRow();
            for (const column of preview.columns) {
                const value = column[i];
                row.insertCell().textContent = Number.isFinite(value) ? Number(value.toPrecision(7)) : '—';
            }
        }
        byId('qc-file-rows-summary').textContent = preview.original_points > preview.displayed_points ?
            'First sampled numeric rows' : 'First eight numeric rows';
        byId('qc-file-header').textContent = (preview.header?.length ? preview.header : preview.labels).join('\n');
    }

    function energyFactor(energies) {
        const declared = preview.units?.[Number(selection.energy)];
        if (units.value === 'keV') return 1000;
        if (units.value === 'eV' || declared === 'eV') return 1;
        if (declared === 'keV') return 1000;
        const sorted = energies.filter(Number.isFinite).sort((a, b) => a - b);
        const middle = Math.floor(sorted.length / 2);
        const median = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
        return median > 0 && median < 100 ? 1000 : 1;
    }

    function seriesPoints(signal, energies, factor) {
        if (!signalReady(signal)) return [];
        const { a, b, formula } = signalFields[signal];
        const numerator = preview.columns[Number(selection[a])];
        const denominator = preview.columns[Number(selection[b])];
        const calculation = selection[formula];
        const points = [];
        for (const [i, energy] of energies.entries()) {
            let value = numerator[i];
            if (!Number.isFinite(energy) || !Number.isFinite(value)) continue;
            if (calculation !== 'raw') {
                const divisor = denominator?.[i];
                if (!Number.isFinite(divisor) || divisor === 0) continue;
                value /= divisor;
                if (calculation !== 'ratio') {
                    if (value <= 0) continue;
                    value = Math.log(value) * (calculation === 'negative_log_ratio' ? -1 : 1);
                }
            }
            if (Number.isFinite(value)) points.push([energy * factor, value]);
        }
        return points.sort((a, b) => a[0] - b[0]);
    }

    function previewPlot() {
        const chart = byId('column-plot-preview');
        const legend = byId('qc-plot-legend');
        const note = byId('column-plot-note');
        chart.replaceChildren();
        legend.replaceChildren();
        if (!columnsReady) { note.textContent = 'Reading the selected scan…'; return; }
        if (!hasColumn(selection.energy)) { note.textContent = 'Choose an energy column.'; return; }
        const energies = preview.columns[Number(selection.energy)] || [];
        const factor = energyFactor(energies);
        const display = byId('qc-plot-signal').value;
        const sample = kind.value === 'reference_only' ? 'Selected foil' : 'Sample';
        const curves = [];
        if (display !== 'reference') curves.push([sample, '#276149', seriesPoints('sample', energies, factor)]);
        if (display !== 'sample' && selection.reference_enabled === 'yes') {
            curves.push(['Reference', '#7565a8', seriesPoints('reference', energies, factor)]);
        }
        const traces = curves.filter(([, , points]) => points.length > 1);
        if (!traces.length) {
            note.textContent = 'Choose the signal columns needed for a preview.';
            return;
        }

        let xmin = Math.min(...traces.map(([, , points]) => points[0][0]));
        let xmax = Math.max(...traces.map(([, , points]) => points[points.length - 1][0]));
        if (xmin === xmax) { note.textContent = 'Choose an energy column with changing values.'; return; }
        if (byId('qc-plot-range').value === 'edge') {
            const points = traces[0][2];
            let best = -Infinity, edge = null;
            for (let i = 1; i < points.length; i++) {
                const [x0, y0] = points[i - 1], [x, y] = points[i];
                if (x <= x0) continue;
                const slope = (y - y0) / (x - x0);
                if (slope > best) { best = slope; edge = x; }
            }
            if (edge !== null) {
                xmin = Math.max(xmin, edge - 40);
                xmax = Math.min(xmax, edge + 100);
            }
        }

        let ymin = Infinity, ymax = -Infinity;
        for (const [, , points] of traces) {
            for (const [x, y] of points) {
                if (x >= xmin && x <= xmax) {
                    ymin = Math.min(ymin, y);
                    ymax = Math.max(ymax, y);
                }
            }
        }
        const pad = (ymax - ymin) * .075 || Math.max(.02, Math.abs(ymin) * .05);
        ymin -= pad; ymax += pad;
        const xpixel = x => 72 + (x - xmin) / (xmax - xmin) * 541;
        const ypixel = y => 285 - (y - ymin) / (ymax - ymin) * 258;
        const el = (parent, tag, attrs, value) => {
            const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
            for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
            if (value !== undefined) node.textContent = value;
            parent.append(node);
            return node;
        };
        const svg = el(chart, 'svg', {
            viewBox: '0 0 640 330', role: 'img', 'aria-label': 'Imported absorption signals versus energy'
        });
        const tick = value => String(Number(value.toPrecision(6)));
        for (let i = 0; i <= 4; i++) {
            const x = xmin + (xmax - xmin) * i / 4, y = ymin + (ymax - ymin) * i / 4;
            el(svg, 'line', { x1: 72, y1: ypixel(y), x2: 613, y2: ypixel(y), stroke: '#dce4de' });
            el(svg, 'text', { x: xpixel(x), y: 303, 'text-anchor': 'middle', 'font-size': 11 }, tick(x));
            el(svg, 'text', { x: 65, y: ypixel(y) + 4, 'text-anchor': 'end', 'font-size': 11 }, tick(y));
        }
        el(svg, 'path', { d: 'M72 27 V285 H613', fill: 'none', stroke: '#52665a' });
        el(svg, 'text', { x: 343, y: 324, 'text-anchor': 'middle', 'font-size': 12 }, 'Energy (eV)');

        for (const [label, color, points] of traces) {
            const inRange = points.filter(([x]) => x >= xmin && x <= xmax);
            let d = '';
            for (const [x, y] of inRange) d += `${d ? 'L' : 'M'}${xpixel(x).toFixed(2)} ${ypixel(y).toFixed(2)} `;
            el(svg, 'path', { d, fill: 'none', stroke: color, 'stroke-width': 1.8, 'data-signal': label });
            const item = document.createElement('span');
            item.textContent = label;
            item.style.setProperty('--signal-color', color);
            legend.append(item);
        }
        note.textContent = preview.original_points > preview.displayed_points ?
            'Preview uses sampled rows. QC uses the full measurement.' : 'Run QC to process the full measurement.';
    }

    function transmissionColumns() {
        const names = preview.labels.map(label => String(label).trim().toLowerCase());
        const indices = ['i0', 'i1', 'i2'].map(name => names.indexOf(name));
        return indices.every(index => index >= 0) ? indices.map(String) : null;
    }

    function refreshSignals() {
        const paired = selection.reference_enabled === 'yes';
        if (!paired) activeSignal = 'sample';
        sampleTab.setAttribute('aria-pressed', String(activeSignal === 'sample'));
        referenceTab.setAttribute('aria-pressed', String(activeSignal === 'reference'));
        referenceTab.disabled = !paired;
        formula.value = selection[signalFields[activeSignal].formula];
        formula.disabled = !columnsReady;
        const detectorColumns = transmissionColumns();
        byId('qc-transmission-preset').disabled = !columnsReady || !detectorColumns;
        byId('qc-preset-note').textContent = detectorColumns ?
            'Transmission uses ln(I0 / I1) for the sample and ln(I1 / I2) for the foil.' :
            'This file does not label all three transmission channels. Choose the signals in the column table.';
        byId('qc-sample-label').textContent = kind.value === 'reference_only' ? 'Selected foil' : 'Sample';
        byId('qc-sample-equation').textContent = expression('sample');
        byId('qc-reference-equation').textContent = paired ? expression('reference') : 'No independent reference selected.';
        previewPlot();
        buttons();
    }

    function syncMode() {
        method.forEach(input => { input.checked = input.value === (manual ? 'manual' : 'automatic'); });
        byId('qc-manual-controls').hidden = !manual;
        byId('qc-preview-manual').hidden = !manual;
        byId('qc-preview-automatic').hidden = manual;
    }

    function fillColumns(data) {
        preview = data;
        selection = Object.fromEntries(Object.entries(data.defaults || {}).map(([key, val]) =>
            [key, val === null || val === undefined ? '' : String(val)]));
        selection.formula ||= 'raw';
        selection.reference_formula ||= 'raw';
        selection.reference_enabled ||= 'no';
        kind.value = selection.reference_enabled === 'yes' ? 'sample_reference' : 'single_spectrum';
        activeSignal = 'sample';
        units.value = 'auto';
        byId('scan-selection-wrap').hidden = (data.scans || []).length < 2;
        const notes = [...(data.reading?.warnings || [])];
        if (!data.confident) notes.unshift('Check the file header before assigning columns.');
        byId('file-reading-note').textContent = notes.join(' ');
        const header = byId('Header info');
        if (header && data.header) header.value = data.header.join('\n');
        fileContents();
        assignmentRows();
        refreshSignals();
    }

    function restoreAutomatic() {
        generation++;
        scanGeneration++;
        if (controller) controller.abort();
        manual = false;
        busy = false;
        columnsReady = true;
        manualEdge = false;
        byId('frank-qc-panel').outerHTML = originalPanel;
        scan.value = '0';
        fillColumns(initialPreview);
        for (const [id, value] of Object.entries(originalMetadata)) setMetadata(id, value);
        Object.values(uploadFields).forEach(id => { byId(id).value = ''; });
        byId('qc-scan').value = '0';
        byId('qc-energy-unit').value = 'auto';
        byId('qc-reference-enabled').value = 'no';
        byId('qc-reference-formula').value = 'raw';
        byId('qc-use-column-selection').value = 'no';
        byId('qc-range-min').value = initial.energy_min ?? '';
        byId('qc-range-max').value = initial.energy_max ?? '';
        byId('qc-confirmation').value = initial.confirmation || '';
        confirmed = Boolean(initial.ready);
        syncMode();
        message(confirmed ? 'Automatic QC results are shown on the left.' :
            'Automatic QC is unavailable. Select columns manually and run QC.', confirmed);
        buttons();
    }

    for (const item of initialPreview.scans || [{ index: 0, label: 'Table 1' }]) {
        scan.add(new Option(item.label + (item.points ? ` · ${item.points} points` : ''), String(item.index)));
    }
    for (const radio of method) {
        radio.addEventListener('change', () => {
            if (radio.value === 'automatic') { restoreAutomatic(); return; }
            manual = true;
            syncMode();
            dirty();
            refreshSignals();
        });
    }
    function selectSignal(signal) {
        activeSignal = signal;
        assignmentRows();
        refreshSignals();
    }
    sampleTab.addEventListener('click', () => selectSignal('sample'));
    referenceTab.addEventListener('click', () => selectSignal('reference'));
    kind.addEventListener('change', () => {
        selection.reference_enabled = kind.value === 'sample_reference' ? 'yes' : 'no';
        if (selection.reference_enabled !== 'yes') activeSignal = 'sample';
        if (kind.value === 'single_spectrum') selection.formula = 'raw';
        dirty();
        assignmentRows();
        refreshSignals();
    });
    formula.addEventListener('change', () => {
        selection[signalFields[activeSignal].formula] = formula.value;
        dirty();
        assignmentRows();
        refreshSignals();
    });
    units.addEventListener('change', () => { dirty(); refreshSignals(); });
    byId('qc-plot-signal').addEventListener('change', previewPlot);
    byId('qc-plot-range').addEventListener('change', previewPlot);
    byId('qc-transmission-preset').addEventListener('click', () => {
        const columns = transmissionColumns();
        if (!columns || !columnsReady) return;
        const [i0, i1, i2] = columns;
        Object.assign(selection, {
            signal_a: i0, signal_b: i1, formula: 'log_ratio',
            reference_enabled: 'yes', reference_a: i1, reference_b: i2, reference_formula: 'log_ratio'
        });
        kind.value = 'sample_reference';
        activeSignal = 'sample';
        dirty();
        assignmentRows();
        refreshSignals();
    });
    for (const id of metadataFields) {
        byId(id).addEventListener('change', () => {
            if (id !== 'Source') manualEdge = true;
            manual = true;
            syncMode();
            dirty();
            refreshSignals();
        });
    }

    function uploadBody() {
        const body = new FormData();
        body.set('dataset_name', byId('qc-dataset-name').value);
        body.set('csrfmiddlewaretoken', form.querySelector('[name=csrfmiddlewaretoken]').value);
        return body;
    }

    scan.addEventListener('change', async () => {
        dirty();
        columnsReady = false;
        assignmentRows();
        refreshSignals();
        const request = ++scanGeneration;
        const body = uploadBody();
        body.set('scan', scan.value);
        message('Reading the selected scan…');
        try {
            const response = await fetch(panel.dataset.scanUrl, { method: 'POST', body });
            const data = await response.json();
            if (request !== scanGeneration) return;
            if (!response.ok) throw new Error(data.error || 'This scan could not be read.');
            columnsReady = true;
            fillColumns(data);
            message('Review the selected scan and run QC.');
        } catch (error) {
            if (request === scanGeneration) message(error.message);
        } finally {
            if (request === scanGeneration) buttons();
        }
    });

    apply.addEventListener('click', async () => {
        if (!canRun()) return;
        dirty();
        busy = true;
        buttons();
        const request = ++generation;
        controller = new AbortController();
        const runManual = manual;
        const chosen = Object.fromEntries(Object.keys(uploadFields).map(key => [key, selection[key] ?? '']));
        chosen.scan = scan.value || '0';
        chosen.energy_unit = units.value;
        const body = uploadBody();
        body.set('mode', runManual ? 'manual' : 'automatic');
        if (runManual) Object.entries(chosen).forEach(([key, value]) => body.set(key, value));
        body.set('Source', runManual ? byId('Source').value : initial.source || byId('Source').value);
        body.set('Element', manualEdge ? byId('Element').value : '');
        body.set('Edge', manualEdge ? byId('Edge').value : '');
        message('Running QC…');
        try {
            const response = await fetch(panel.dataset.applyUrl, { method: 'POST', body, signal: controller.signal });
            const value = await response.json();
            if (request !== generation) return;
            if (!response.ok) throw new Error(value.error || 'QC could not be completed. Review the columns.');
            byId('frank-qc-panel').outerHTML = value.html;
            for (const [key, id] of Object.entries(uploadFields)) byId(id).value = chosen[key];
            byId('qc-use-column-selection').value = runManual ? 'yes' : 'no';
            byId('qc-confirmation').value = value.confirmation;
            byId('qc-range-min').value = value.energy_min;
            byId('qc-range-max').value = value.energy_max;
            setMetadata('Source', value.source);
            setMetadata('Element', value.element);
            setMetadata('Edge', value.edge);
            confirmed = true;
            message('QC is complete. Updated plots and calibration are shown on the left.', true);
            const results = byId('frank-qc-panel');
            const details = results.querySelector('.upload-qc-report');
            if (details) details.open = true;
            results.focus();
        } catch (error) {
            if (request === generation && error.name !== 'AbortError') message(error.message);
        } finally {
            if (request === generation) {
                busy = false;
                buttons();
            }
        }
    });
    panel.closest('form').addEventListener('submit', event => event.preventDefault());
    form.addEventListener('submit', event => {
        if (!confirmed || busy || !columnsReady) {
            event.preventDefault();
            message('Run QC on the current columns before submitting.');
        }
    });
    restoreAutomatic();
})();
