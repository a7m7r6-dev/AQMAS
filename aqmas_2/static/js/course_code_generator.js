document.addEventListener('DOMContentLoaded', function () {
    const codeInput = document.getElementById('id_course_code');
    const englishNameInput = document.getElementById('id_english_name');
    const courseNameInput = document.getElementById('id_course_name');
    const arabicNameInput = document.getElementById('id_arabic_name');
    const levelSelect = document.getElementById('id_level_number');
    const semesterSelect = document.getElementById('id_semester_number');
    const domainSelect = document.getElementById('id_domain');
    const orderInput = document.getElementById('id_order_in_domain');
    const isElectiveCheckbox = document.getElementById('id_is_elective');

    if (!codeInput) return;

    // Track whether user intentionally typed a custom code
    let userManuallyEdited = false;

    codeInput.addEventListener('input', function () {
        if (codeInput.value.trim().length > 0) {
            userManuallyEdited = true;
        } else {
            userManuallyEdited = false;
            updateCode();
        }
    });

    function getPrefix() {
        const eng = (englishNameInput && englishNameInput.value ? englishNameInput.value : '') ||
                    (courseNameInput && courseNameInput.value ? courseNameInput.value : '');
        const clean = eng.replace(/[^a-zA-Z]/g, '').toUpperCase();
        if (clean.length >= 2) {
            return clean.substring(0, 2);
        }
        const ar = arabicNameInput && arabicNameInput.value ? arabicNameInput.value : '';
        if (ar.includes('إنجليز') || ar.includes('انجليز')) return 'EN';
        if (ar.includes('عرب')) return 'AR';
        if (ar.includes('رياض')) return 'MA';
        if (ar.includes('إسلام') || ar.includes('اسلام')) return 'IS';
        if (ar.includes('إدار') || ar.includes('ادار')) return 'MA';
        if (ar.includes('حاسوب')) return 'CS';
        if (ar.includes('شبك') || ar.includes('برمج') || ar.includes('تكنولوج')) return 'IT';
        return clean.length === 1 ? clean + 'X' : 'IT';
    }

    function getDomainCode() {
        if (isElectiveCheckbox && isElectiveCheckbox.checked) {
            return 'E';
        }
        if (!domainSelect || !domainSelect.value) return '0';
        const optText = domainSelect.options[domainSelect.selectedIndex]?.text || '';
        const match = optText.match(/(\d+)/);
        return match ? match[1] : '0';
    }

    function updateCode() {
        if (userManuallyEdited) return;

        const prefix = getPrefix();
        const level = levelSelect && levelSelect.value ? levelSelect.value : '1';
        const sem = semesterSelect && semesterSelect.value ? semesterSelect.value : '1';
        const dom = getDomainCode();
        const order = orderInput && orderInput.value ? orderInput.value : '1';

        const generated = `${prefix}${level}${sem}${dom}${order}`;
        codeInput.value = generated;

        // Visual helper indicator under the code input
        let indicator = document.getElementById('course_code_indicator');
        if (!indicator) {
            indicator = document.createElement('div');
            indicator.id = 'course_code_indicator';
            indicator.style.color = '#1d4ed8';
            indicator.style.fontSize = '12px';
            indicator.style.fontWeight = 'bold';
            indicator.style.marginTop = '4px';
            indicator.style.padding = '3px 8px';
            indicator.style.background = '#eff6ff';
            indicator.style.borderRadius = '4px';
            indicator.style.border = '1px solid #bfdbfe';
            indicator.style.display = 'inline-block';
            codeInput.parentNode.appendChild(indicator);
        }
        indicator.textContent = `⚡ كود تم استخراجه وتوليده تلقائياً: ${generated} (أول حرفين + المستوى + الترم + المجال + الترتيب)`;
    }

    // Attach real-time input and change listeners
    const fieldsToWatch = [
        englishNameInput,
        courseNameInput,
        arabicNameInput,
        levelSelect,
        semesterSelect,
        domainSelect,
        orderInput,
        isElectiveCheckbox
    ];

    fieldsToWatch.forEach(el => {
        if (el) {
            el.addEventListener('input', updateCode);
            el.addEventListener('change', updateCode);
        }
    });

    // Elective group dynamic helper preview
    const electiveGroupSelect = document.getElementById('id_elective_group');
    const courseTypeSelect = document.getElementById('id_course_type_1');

    function updateElectiveUI() {
        const isElective = (isElectiveCheckbox && isElectiveCheckbox.checked) ||
                           (courseTypeSelect && courseTypeSelect.value && (courseTypeSelect.value.includes('اختياري') || courseTypeSelect.value === 'optional'));

        let infoBox = document.getElementById('elective_group_info_box');
        if (!infoBox && electiveGroupSelect) {
            infoBox = document.createElement('div');
            infoBox.id = 'elective_group_info_box';
            infoBox.style.cssText = 'margin-top: 8px; padding: 10px 14px; background: #f0fdf4; border: 1.5px solid #86efac; border-radius: 6px; font-size: 12px; color: #166534; line-height: 1.6;';
            electiveGroupSelect.parentNode.appendChild(infoBox);
        }

        if (infoBox) {
            if (isElective) {
                infoBox.style.display = 'block';
                const curGrp = electiveGroupSelect ? electiveGroupSelect.value : '1';
                infoBox.innerHTML = `
                    <div style="font-weight: 800; font-size: 13px; margin-bottom: 6px; color: #15803d;">
                        🎯 تم تحديد المقرر كمقرر اختياري (Elective Course):
                    </div>
                    <div style="background: white; padding: 8px 10px; border-radius: 4px; border: 1px solid #bbf7d0; margin-bottom: 6px;">
                        <div style="font-weight: bold; margin-bottom: 4px;">📌 توزيع المقررات في المجموعات الاختيارية المسجلة حالياً:</div>
                        <div style="padding: 2px 0;">• <strong>اختياري 1 (المستوى 4 - ترم 1):</strong> تحليل البيانات الضخمة (IT41E1) | تطبيقات تعلم الآلة (IT41E2) | أمن واختبار اختراق النظم (IT41E3)</div>
                        <div style="padding: 2px 0;">• <strong>اختياري 2 (المستوى 4 - ترم 2):</strong> إنترنت الأشياء (IT42E4) | حوسبة السحاب (IT42E5) | برمجة تطبيقات الموبايل (IT42E6)</div>
                    </div>
                    <div style="font-weight: bold; color: #047857;">
                        👉 سيتم تسكين هذا المقرر تحت: <u>المجموعة الاختيارية (${curGrp || '1'})</u>
                    </div>
                `;
            } else {
                infoBox.style.display = 'none';
            }
        }
    }

    if (isElectiveCheckbox) {
        isElectiveCheckbox.addEventListener('change', function () {
            updateElectiveUI();
            updateCode();
        });
    }
    if (courseTypeSelect) {
        courseTypeSelect.addEventListener('change', function () {
            if (courseTypeSelect.value.includes('اختياري') || courseTypeSelect.value === 'optional') {
                if (isElectiveCheckbox) isElectiveCheckbox.checked = true;
            }
            updateElectiveUI();
            updateCode();
        });
    }
    if (electiveGroupSelect) {
        electiveGroupSelect.addEventListener('change', updateElectiveUI);
    }
    updateElectiveUI();

    // Auto-fill on initial page load if empty
    if (!codeInput.value || codeInput.value.trim() === '') {
        updateCode();
    }
});

