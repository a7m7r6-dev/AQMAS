document.addEventListener('DOMContentLoaded', function () {
    const codeInput = document.getElementById('id_course_code');
    const englishNameInput = document.getElementById('id_english_name');
    const arabicNameInput = document.getElementById('id_arabic_name');
    const levelSelect = document.getElementById('id_level_number');
    const semesterSelect = document.getElementById('id_semester_number');
    const domainSelect = document.getElementById('id_domain');
    const orderInput = document.getElementById('id_order_in_domain');
    const isElectiveCheckbox = document.getElementById('id_is_elective');
    const electiveGroupSelect = document.getElementById('id_elective_group');
    const courseTypeSelect = document.getElementById('id_course_type_1');

    if (!codeInput) return;

    // Track whether user intentionally typed a custom code
    let userManuallyEdited = codeInput.value.trim().length > 0;

    codeInput.addEventListener('input', function () {
        if (codeInput.value.trim().length > 0) {
            userManuallyEdited = true;
        } else {
            userManuallyEdited = false;
            updateCode();
        }
    });

    function isElectiveSelected() {
        if (isElectiveCheckbox && isElectiveCheckbox.checked) {
            return true;
        }
        if (courseTypeSelect && courseTypeSelect.value) {
            const val = courseTypeSelect.value.trim();
            return val.includes('اختياري') || val.toLowerCase() === 'optional';
        }
        return false;
    }

    function getPrefix() {
        const eng = englishNameInput && englishNameInput.value ? englishNameInput.value : '';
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
        if (isElectiveSelected()) {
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

        let indicator = document.getElementById('course_code_indicator');
        if (!indicator) {
            indicator = document.createElement('div');
            indicator.id = 'course_code_indicator';
            indicator.style.cssText = 'color:#1d4ed8;font-size:12px;font-weight:bold;margin-top:4px;padding:3px 8px;background:#eff6ff;border-radius:4px;border:1px solid #bfdbfe;display:inline-block;';
            codeInput.parentNode.appendChild(indicator);
        }
        indicator.textContent = `⚡ كود تم توليده تلقائياً: ${generated} (أول حرفين + المستوى + الترم + المجال + الترتيب)`;
    }

    const electiveGroupRow = electiveGroupSelect
        ? (
            document.querySelector('.form-row.field-elective_group') ||
            electiveGroupSelect.closest('.form-row') ||
            electiveGroupSelect.closest('.form-group') ||
            electiveGroupSelect.closest('tr') ||
            electiveGroupSelect.parentNode
        )
        : null;

    function syncCourseTypeWithGroup(grpVal) {
        if (!courseTypeSelect) return;
        const target = grpVal === '1' ? 'متطلب اختياري (1)' : (grpVal === '2' ? 'متطلب اختياري (2)' : 'اختياري');
        for (let i = 0; i < courseTypeSelect.options.length; i++) {
            if (courseTypeSelect.options[i].value === target) {
                courseTypeSelect.selectedIndex = i;
                return;
            }
        }
    }

    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
    }

    function updateElectiveUI() {
        const elective = isElectiveSelected();

        if (electiveGroupRow) {
            electiveGroupRow.style.display = elective ? '' : 'none';
        }
        if (electiveGroupSelect) {
            electiveGroupSelect.required = elective;
            if (!elective) {
                electiveGroupSelect.value = '';
            } else {
                electiveGroupSelect.style.border = '2px solid #10b981';
                electiveGroupSelect.style.borderRadius = '4px';
            }
        }

        let infoBox = document.getElementById('elective_group_info_box');
        if (!infoBox && electiveGroupSelect) {
            infoBox = document.createElement('div');
            infoBox.id = 'elective_group_info_box';
            infoBox.style.cssText = 'margin-top:8px;padding:10px 14px;background:#f0fdf4;border:1.5px solid #86efac;border-radius:6px;font-size:12px;color:#166534;line-height:1.6;';
            electiveGroupSelect.parentNode.appendChild(infoBox);
        }

        if (infoBox && electiveGroupSelect) {
            if (elective) {
                infoBox.style.display = 'block';
                const curGrp = electiveGroupSelect.value;
                const groupLines = [];
                for (let i = 0; i < electiveGroupSelect.options.length; i++) {
                    const opt = electiveGroupSelect.options[i];
                    if (opt.value) {
                        const activeMark = opt.value === curGrp ? ' ✅' : '';
                        groupLines.push(`<div style="padding:2px 0;">• <strong>${escapeHtml(opt.text)}</strong>${activeMark}</div>`);
                    }
                }
                const selectedMsg = curGrp
                    ? `👉 سيتم تسكين هذا المقرر تحت: <u>اختياري (${escapeHtml(curGrp)})</u>`
                    : '⚠️ يرجى اختيار المجموعة من القائمة أعلاه (اختياري 1 أو اختياري 2).';
                infoBox.innerHTML = `
                    <div style="font-weight:800;font-size:13px;margin-bottom:6px;color:#15803d;">
                        🎯 تم تحديد المقرر كمقرر اختياري (Elective Course):
                    </div>
                    <div style="background:#ffffff;padding:8px 10px;border-radius:4px;border:1px solid #bbf7d0;margin-bottom:6px;">
                        <div style="font-weight:bold;margin-bottom:4px;">📌 المجموعات الاختيارية والمقررات المسجلة حالياً:</div>
                        ${groupLines.join('')}
                    </div>
                    <div style="font-weight:bold;color:#047857;">
                        ${selectedMsg}
                    </div>
                `;
            } else {
                infoBox.style.display = 'none';
            }
        }
    }

    // Attach real-time input and change listeners
    const fieldsToWatch = [
        englishNameInput,
        arabicNameInput,
        levelSelect,
        semesterSelect,
        domainSelect,
        orderInput,
    ];

    fieldsToWatch.forEach(el => {
        if (el) {
            el.addEventListener('input', updateCode);
            el.addEventListener('change', updateCode);
        }
    });

    if (isElectiveCheckbox) {
        isElectiveCheckbox.addEventListener('change', function () {
            if (isElectiveCheckbox.checked) {
                if (courseTypeSelect && !courseTypeSelect.value.includes('اختياري')) {
                    syncCourseTypeWithGroup(electiveGroupSelect ? electiveGroupSelect.value : '');
                }
            } else {
                if (courseTypeSelect && (courseTypeSelect.value.includes('اختياري') || courseTypeSelect.value.toLowerCase() === 'optional')) {
                    for (let i = 0; i < courseTypeSelect.options.length; i++) {
                        if (courseTypeSelect.options[i].value === 'متطلب برنامج' || courseTypeSelect.options[i].value === 'إجباري') {
                            courseTypeSelect.selectedIndex = i;
                            break;
                        }
                    }
                }
            }
            updateElectiveUI();
            updateCode();
        });
    }

    if (courseTypeSelect) {
        courseTypeSelect.addEventListener('change', function () {
            const val = courseTypeSelect.value || '';
            const isTypeElective = val.includes('اختياري') || val.toLowerCase() === 'optional';
            if (isElectiveCheckbox) {
                isElectiveCheckbox.checked = isTypeElective;
            }
            if (isTypeElective && electiveGroupSelect) {
                if (val.includes('(1)')) electiveGroupSelect.value = '1';
                else if (val.includes('(2)')) electiveGroupSelect.value = '2';
            }
            updateElectiveUI();
            updateCode();
        });
    }

    if (electiveGroupSelect) {
        electiveGroupSelect.addEventListener('change', function () {
            if (electiveGroupSelect.value) {
                if (isElectiveCheckbox) isElectiveCheckbox.checked = true;
                syncCourseTypeWithGroup(electiveGroupSelect.value);
            }
            updateElectiveUI();
            updateCode();
        });
    }

    updateElectiveUI();
    if (!codeInput.value || codeInput.value.trim() === '') {
        updateCode();
    }
});
