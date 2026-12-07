// Vista compartida por el catálogo y la cita abierta desde el chat.
function renderPimsDocument(container, doc, provisionId) {
    container.replaceChildren();
    function add(parent, tag, value) {
        const element = document.createElement(tag);
        element.textContent = value;
        parent.append(element);
        return element;
    }
    add(container, 'h3', doc.code + ' · ' + doc.title);
    add(container, 'p', [doc.kind,doc.period,'v'+doc.version,doc.date,doc.owner,doc.state,doc.file]
        .filter(Boolean).join(' · ') + ' · Simulación académica');
    if (doc.balance) add(container, 'p', doc.balance).className = 'chat-text';
    const matrix = doc.file.toLowerCase().endsWith('.xlsx');
    let table, headings, focus;
    for (const section of doc.sections) {
        let element;
        if (matrix) {
            const fields = new Map(section.content.split('\n').map(line => {
                const colon = line.indexOf(': ');
                return [line.slice(0,colon), line.slice(colon+2)];
            }));
            const keys = [...fields.keys()];
            if (!table || JSON.stringify(keys) !== JSON.stringify(headings)) {
                headings = keys;
                const scroll = add(container, 'div', '');
                scroll.className = 'document-table-scroll';
                table = add(scroll, 'table', '');
                table.className = 'dpo-table';
                const header = table.createTHead().insertRow();
                for (const name of ['Localizador', ...headings]) add(header,'th',name);
                table.createTBody();
            }
            element = table.tBodies[0].insertRow();
            for (const value of [section.locator,...fields.values()]) add(element,'td',value);
        } else {
            element = add(container,'section','');
            add(element,'h4',section.locator);
            add(element,'p',section.content).className = 'chat-text';
        }
        if (section.id === provisionId) {
            focus = element;
            element.setAttribute('aria-label','Apartado citado');
            add(matrix ? element.cells[0] : element,'strong',' · Apartado citado');
        }
    }
    focus?.scrollIntoView?.({block:'nearest'});
}
