(function () {
    "use strict";

    function initCourseAdmin() {
        var electiveModeSelect = document.getElementById("id_elective_mode");
        var parentSelect = document.getElementById("id_parent_elective_course");
        var parentRow =
            document.querySelector(".field-parent_elective_course") ||
            (parentSelect ? parentSelect.closest(".form-row") : null);

        function syncParentElectiveVisibility() {
            if (!electiveModeSelect || !parentRow) {
                return;
            }
            var isOption = electiveModeSelect.value === "elective_option";
            if (isOption) {
                parentRow.style.display = "";
            } else {
                parentRow.style.display = "none";
                if (parentSelect && parentSelect.value !== "") {
                    parentSelect.value = "";
                }
            }
        }

        if (electiveModeSelect) {
            electiveModeSelect.addEventListener("change", syncParentElectiveVisibility);
            syncParentElectiveVisibility();
        }

        var lecInput = document.getElementById("id_lecture_hours");
        var pracInput = document.getElementById("id_practical_hours");
        var tutInput = document.getElementById("id_tutorial_hours");
        var trnInput = document.getElementById("id_training_hours");
        var creditReadonly = document.querySelector(".field-credit_hours .readonly");

        function parseHours(el) {
            if (!el) {
                return 0;
            }
            var num = parseFloat(el.value);
            return isNaN(num) || num < 0 ? 0 : num;
        }

        function updateCreditHoursPreview() {
            if (!creditReadonly) {
                return;
            }
            var lec = parseHours(lecInput);
            var prac = parseHours(pracInput);
            var tut = parseHours(tutInput);
            var trn = parseHours(trnInput);
            var raw = lec + prac / 2 + tut / 2 + trn / 3;
            var rounded = Math.round((raw + Number.EPSILON) * 100) / 100;
            var formatted = parseFloat(rounded.toFixed(2)).toString();
            creditReadonly.textContent = formatted;
        }

        [lecInput, pracInput, tutInput, trnInput].forEach(function (inputEl) {
            if (inputEl) {
                inputEl.addEventListener("input", updateCreditHoursPreview);
                inputEl.addEventListener("change", updateCreditHoursPreview);
            }
        });

        updateCreditHoursPreview();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initCourseAdmin);
    } else {
        initCourseAdmin();
    }
})();
