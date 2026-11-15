/**
 * AQMAS Core Frontend Interactive Engine (Vanilla JS)
 * - Modern Stepper Tabs navigation with URL hash & state persistence
 * - Interactive Alignment Matrix cell toggler with micro-interactions & feedback
 * - Instant table filtering & fuzzy search
 * - Accessible focus rings & keyboard navigation
 * - Toast notifications
 */

document.addEventListener("DOMContentLoaded", function () {
    initStepperTabs();
    initClickableMatrices();
    initTableSearch();
    initAutoDismissAlerts();
});

function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

/**
 * دالة تبديل خلايا المصفوفات التوافقية بنقرة واحدة (PILOs × POs / CILOs × Topics / GA × PILOs)
 * تدعم التبديل الفوري مع الحفظ التلقائي في الخلفية عبر Ajax وعرض Toast notification
 */
function toggleMatrixCell(cell) {
    if (!cell) return;
    
    // فحص ما إذا كانت الخلية مقفلة
    if (cell.closest("table") && cell.closest("table").dataset.readonly === "true") {
        return;
    }

    const hiddenInput = cell.querySelector("input[type='hidden']");
    const checkbox = cell.querySelector("input[type='checkbox']");
    const iconSpan = cell.querySelector(".toggle-icon, .toggle-symbol");

    let isNowChecked = false;

    if (hiddenInput) {
        const currentVal = hiddenInput.value === "1";
        isNowChecked = !currentVal;
        hiddenInput.value = isNowChecked ? "1" : "0";
    } else if (checkbox) {
        checkbox.checked = !checkbox.checked;
        isNowChecked = checkbox.checked;
    } else {
        isNowChecked = !cell.classList.contains("is-checked") && !cell.classList.contains("checked");
    }

    // تحديث الأصناف (Classes) والتوافقية والوصول لذوي الاحتياجات (ARIA)
    if (isNowChecked) {
        cell.classList.add("is-checked");
        cell.classList.add("checked");
        cell.setAttribute("aria-checked", "true");
        if (iconSpan) {
            iconSpan.innerHTML = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" style="color: #059669; vertical-align: middle;"><polyline points="20 6 9 17 4 12"></polyline></svg>`;
        }
        cell.style.transform = "scale(1.08)";
        setTimeout(() => { cell.style.transform = ""; }, 140);
    } else {
        cell.classList.remove("is-checked");
        cell.classList.remove("checked");
        cell.setAttribute("aria-checked", "false");
        if (iconSpan) {
            iconSpan.innerHTML = `<span style="color: #94a3b8; font-weight: 700;">—</span>`;
        }
    }

    // الحفظ التلقائي في الخلفية إذا كانت بيانات المصفوفة محددة
    const matrixType = cell.dataset.matrixType;
    const rowId = cell.dataset.rowId;
    const colId = cell.dataset.colId;
    const specId = cell.dataset.specId;

    if (matrixType && rowId && colId) {
        const csrftoken = getCookie('csrftoken') || document.querySelector('[name=csrfmiddlewaretoken]')?.value;
        fetch('/api/toggle-matrix-cell/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrftoken,
            },
            body: JSON.stringify({
                matrix_type: matrixType,
                row_id: rowId,
                col_id: colId,
                value: isNowChecked,
                spec_id: specId
            })
        })
        .then(res => res.json())
        .then(data => {
            if (data.status === 'ok') {
                showAqmasToast(data.message || 'تم الحفظ في الخلفية بنجاح ✓', 'success');
            } else {
                showAqmasToast(data.message || 'تعذر الحفظ التلقائي', 'error');
            }
        })
        .catch(err => {
            console.error('Auto-save error:', err);
        });
    }
}
window.toggleMatrixCell = toggleMatrixCell;

function initClickableMatrices() {
    document.querySelectorAll(".matrix-cell-toggle, .matrix-toggle-cell").forEach((cell) => {
        // تعيين خصائص الوصول الرقمي (A11y ARIA)
        if (!cell.hasAttribute("role")) {
            cell.setAttribute("role", "button");
        }
        if (!cell.hasAttribute("tabindex")) {
            cell.setAttribute("tabindex", "0");
        }
        const isChecked = cell.classList.contains("is-checked") || cell.classList.contains("checked");
        cell.setAttribute("aria-checked", isChecked ? "true" : "false");

        if (!cell.getAttribute("data-matrix-bound")) {
            cell.setAttribute("data-matrix-bound", "true");
            // دعم التنقل والتبديل عبر لوحة المفاتيح (Enter أو المسافة)
            cell.addEventListener("keydown", function (e) {
                if (e.key === "Enter" || e.key === " " || e.keyCode === 32 || e.keyCode === 13) {
                    e.preventDefault();
                    toggleMatrixCell(this);
                }
            });
            if (!cell.getAttribute("onclick")) {
                cell.addEventListener("click", function (e) {
                    if (e.target.tagName === "INPUT" && e.target.type === "checkbox") {
                        return;
                    }
                    toggleMatrixCell(this);
                });
            }
        }
    });
}

function initStepperTabs() {
    const stepButtons = document.querySelectorAll("[data-step-target]");
    if (!stepButtons.length) return;

    function activateStep(stepId) {
        document.querySelectorAll("[data-step-target]").forEach((btn) => {
            btn.classList.toggle("active", btn.getAttribute("data-step-target") === stepId);
        });
        document.querySelectorAll(".aqmas-step-pane").forEach((pane) => {
            pane.classList.toggle("active", pane.id === stepId);
        });
        if (history.replaceState) {
            history.replaceState(null, null, "#" + stepId);
        }
    }

    stepButtons.forEach((btn) => {
        btn.addEventListener("click", function () {
            activateStep(this.getAttribute("data-step-target"));
        });
    });

    document.querySelectorAll("[data-next-step]").forEach((btn) => {
        btn.addEventListener("click", function () {
            activateStep(this.getAttribute("data-next-step"));
            window.scrollTo({ top: 0, behavior: "smooth" });
        });
    });

    const hash = window.location.hash.replace("#", "");
    if (hash && document.getElementById(hash)) {
        activateStep(hash);
    }
}

function initTableSearch() {
    document.querySelectorAll("[data-search-input]").forEach((input) => {
        const targetId = input.getAttribute("data-search-input");
        const table = document.getElementById(targetId);
        if (!table) return;

        input.addEventListener("input", function () {
            const q = this.value.trim().toLowerCase();
            table.querySelectorAll("tbody tr").forEach((tr) => {
                const text = tr.textContent.toLowerCase();
                tr.style.display = text.includes(q) ? "" : "none";
            });
        });
    });
}

function initAutoDismissAlerts() {
    // إخفاء التنبيهات بنعومة بعد 6 ثوانٍ مع إمكانية الإغلاق اليدوي
    document.querySelectorAll(".validation-gate-card:not(.has-errors), .feedback-alert.success").forEach((el) => {
        setTimeout(() => {
            el.style.transition = "opacity 0.4s ease, transform 0.4s ease";
            el.style.opacity = "0";
            el.style.transform = "translateY(-6px)";
            setTimeout(() => { el.style.display = "none"; }, 400);
        }, 6500);
    });
}

function showAqmasToast(message, type = "info") {
    let container = document.querySelector(".aqmas-toast-container");
    if (!container) {
        container = document.createElement("div");
        container.className = "aqmas-toast-container";
        container.style.cssText = "position: fixed; bottom: 24px; left: 24px; z-index: 9999; display: flex; flex-direction: column; gap: 8px;";
        document.body.appendChild(container);
    }
    const toast = document.createElement("div");
    toast.className = `aqmas-toast aqmas-toast-${type}`;
    toast.style.cssText = "background: #0f172a; color: #ffffff; padding: 12px 18px; border-radius: 8px; font-size: 13px; font-weight: 600; box-shadow: 0 10px 25px rgba(0,0,0,0.25); display: flex; align-items: center; gap: 10px; animation: slideUpToast 0.25s ease;";
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = "0";
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}
window.showAqmasToast = showAqmasToast;
