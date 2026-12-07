/* ==========================================================================
   AQMAS Academic Structure — حساب حيّ للساعات المعتمدة واقتراح رمز المقرر تلقائياً للدكتور
   ========================================================================== */

(function () {
    "use strict";

    function computeCredits(lec, prac, tut, trn) {
        var raw = lec + (prac / 2) + (tut / 2) + (trn / 3);
        var rounded = Math.round((raw + Number.EPSILON) * 100) / 100;
        return parseFloat(rounded.toFixed(2)).toString();
    }

    function guessCodePrefix(enName, arName) {
        var letters = (enName || "").replace(/[^A-Za-z]/g, "").toUpperCase();
        if (letters.length >= 2) {
            return letters.slice(0, 2);
        }
        if (letters.length === 1) {
            return letters + "X";
        }
        var ar = arName || "";
        if (ar.indexOf("إنجليز") !== -1 || ar.indexOf("انجليز") !== -1) return "EN";
        if (ar.indexOf("عرب") !== -1) return "AR";
        if (ar.indexOf("رياض") !== -1) return "MAT";
        if (ar.indexOf("إسلام") !== -1 || ar.indexOf("اسلام") !== -1) return "IS";
        if (ar.indexOf("إدار") !== -1 || ar.indexOf("ادار") !== -1) return "MAN";
        if (ar.indexOf("حاسوب") !== -1) return "CS";
        return "IT";
    }

    function bindCourseFormPreview(form) {
        var lecInp = form.querySelector("input[name='lecture_hours']");
        var pracInp = form.querySelector("input[name='practical_hours']");
        var tutInp = form.querySelector("input[name='tutorial_hours']");
        var trnInp = form.querySelector("input[name='training_hours']");
        var chBadge = form.querySelector(".js-live-credit-hours");

        var arInp = form.querySelector("input[name='arabic_name']");
        var enInp = form.querySelector("input[name='english_name']");
        var domSel = form.querySelector("select[name='domain_id']");
        var codeInp = form.querySelector("input[name='course_code']");
        var lvlVal = form.getAttribute("data-level") || "1";
        var semVal = form.getAttribute("data-sem") || "1";
        var isSlot = form.getAttribute("data-is-slot") === "1";

        function numVal(el) {
            if (!el) return 0;
            var n = parseFloat(el.value);
            return isNaN(n) || n < 0 ? 0 : n;
        }

        function refreshHours() {
            if (!chBadge) return;
            var ch = computeCredits(numVal(lecInp), numVal(pracInp), numVal(tutInp), numVal(trnInp));
            chBadge.textContent = ch + " ساعة معتمدة";
        }

        function refreshCodePlaceholder() {
            if (!codeInp) return;
            var prefix = guessCodePrefix(enInp ? enInp.value : "", arInp ? arInp.value : "");
            var domTheme = "0";
            if (isSlot) {
                domTheme = "E";
            } else if (domSel && domSel.selectedOptions && domSel.selectedOptions[0]) {
                domTheme = domSel.selectedOptions[0].getAttribute("data-theme-code") || "0";
            }
            codeInp.placeholder = "تلقائي مثل: " + prefix + lvlVal + semVal + domTheme + "1";
        }

        [lecInp, pracInp, tutInp, trnInp].forEach(function (el) {
            if (el) el.addEventListener("input", refreshHours);
        });
        [arInp, enInp, domSel].forEach(function (el) {
            if (el) {
                el.addEventListener("input", refreshCodePlaceholder);
                el.addEventListener("change", refreshCodePlaceholder);
            }
        });

        refreshHours();
        refreshCodePlaceholder();
    }

    function initStructureForms() {
        document.querySelectorAll(".js-course-builder-form").forEach(bindCourseFormPreview);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initStructureForms);
    } else {
        initStructureForms();
    }
})();
