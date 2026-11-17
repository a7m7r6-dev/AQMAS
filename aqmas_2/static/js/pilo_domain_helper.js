document.addEventListener('DOMContentLoaded', function () {
    const codeInput = document.getElementById('id_plo_code');
    const domainSelect = document.getElementById('id_pilos_type');

    if (!codeInput || !domainSelect) return;

    const domainSymbols = {
        'A': {
            name: 'المعرفة والفهم (Knowledge & Understanding)',
            symbols: ['A1', 'A2']
        },
        'B': {
            name: 'المهارات الذهنية والفكرية (Intellectual Skills)',
            symbols: ['B1', 'B2', 'B3', 'B4']
        },
        'C': {
            name: 'المهارات المهنية والعملية (Professional Skills)',
            symbols: ['C1', 'C2', 'C3']
        },
        'D': {
            name: 'المهارات العامة والقابلة للنقل (Transferable Skills)',
            symbols: ['D1', 'D2']
        }
    };

    function getSelectedDomainCode() {
        const val = (domainSelect.value || '').trim();
        const low = val.toLowerCase();
        if (low.includes('knowledge') || low === 'a') return 'A';
        if (low.includes('cognitive') || low.includes('intellectual') || low === 'b') return 'B';
        if (low.includes('practical') || low.includes('professional') || low === 'c') return 'C';
        if (low.includes('general') || low.includes('transferable') || low === 'd') return 'D';
        return 'A';
    }

    function setDomainByCode(prefix) {
        const p = prefix.toUpperCase();
        for (let i = 0; i < domainSelect.options.length; i++) {
            const optVal = domainSelect.options[i].value;
            const optText = domainSelect.options[i].text.toUpperCase();
            if (optVal === p || optText.startsWith(p + ' -') || optVal.toUpperCase().startsWith(p)) {
                domainSelect.selectedIndex = i;
                renderHelperPills();
                break;
            }
        }
    }

    function renderHelperPills() {
        const domCode = getSelectedDomainCode();
        const info = domainSymbols[domCode] || domainSymbols['A'];

        let container = document.getElementById('pilo_domain_pills_container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'pilo_domain_pills_container';
            container.style.marginTop = '6px';
            container.style.padding = '8px 12px';
            container.style.background = '#f0fdf4';
            container.style.border = '1px solid #bbf7d0';
            container.style.borderRadius = '6px';
            container.style.fontSize = '12px';
            codeInput.parentNode.appendChild(container);
        }

        container.innerHTML = `
            <div style="font-weight: bold; color: #166534; margin-bottom: 5px;">
                📌 المجال الأكاديمي: ${info.name} — الرموز التابعة له:
            </div>
            <div id="pilo_pills_btns" style="display: flex; gap: 6px; flex-wrap: wrap;"></div>
        `;

        const btnsDiv = container.querySelector('#pilo_pills_btns');
        info.symbols.forEach(sym => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.textContent = sym;
            const isSelected = (codeInput.value || '').trim().toUpperCase() === sym;
            btn.style.padding = '4px 10px';
            btn.style.borderRadius = '4px';
            btn.style.cursor = 'pointer';
            btn.style.fontWeight = 'bold';
            btn.style.fontSize = '12px';
            btn.style.border = isSelected ? '2px solid #15803d' : '1px solid #86efac';
            btn.style.background = isSelected ? '#22c55e' : '#ffffff';
            btn.style.color = isSelected ? '#ffffff' : '#166534';

            btn.addEventListener('click', function () {
                codeInput.value = sym;
                renderHelperPills();
            });
            btnsDiv.appendChild(btn);
        });
    }

    domainSelect.addEventListener('change', renderHelperPills);

    codeInput.addEventListener('input', function () {
        const val = codeInput.value.trim().toUpperCase();
        if (val.length >= 1) {
            const first = val[0];
            if (['A', 'B', 'C', 'D'].includes(first)) {
                const currentDom = getSelectedDomainCode();
                if (currentDom !== first) {
                    setDomainByCode(first);
                    return;
                }
            }
        }
        renderHelperPills();
    });

    // Initial render
    renderHelperPills();
});

