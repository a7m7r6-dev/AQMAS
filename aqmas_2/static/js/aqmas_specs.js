/* ==========================================================================
   AQMAS Program Specs — محرك التفاعلات الفورية للدكاترة ولجان التوصيف (Vanilla JS)
   لا يحتاج أي مكتبات خارجية ويعمل محلياً بالكامل (Offline-Ready)
   ========================================================================== */

(function () {
    "use strict";

    function getCsrfToken() {
        var input = document.querySelector("input[name='csrfmiddlewaretoken']");
        if (input && input.value) {
            return input.value;
        }
        var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    var toastTimer = null;
    function showSaveToast(message, state) {
        var toast = document.getElementById("aq-save-toast");
        if (!toast) {
            return;
        }
        toast.textContent = message;
        toast.classList.remove("is-success", "is-error");
        if (state === "success") {
            toast.classList.add("is-success");
        } else if (state === "error") {
            toast.classList.add("is-error");
        }
        toast.classList.add("is-visible");
        if (toastTimer) {
            clearTimeout(toastTimer);
        }
        toastTimer = setTimeout(function () {
            toast.classList.remove("is-visible");
        }, 2200);
    }

    function postJson(url, payload) {
        showSaveToast("جاري الحفظ تلقائياً...", "pending");
        return fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken(),
                "X-Requested-With": "XMLHttpRequest"
            },
            body: JSON.stringify(payload)
        }).then(function (resp) {
            if (!resp.ok) {
                throw new Error("HTTP " + resp.status);
            }
            return resp.json();
        });
    }

    function updateReadinessHeader(passedCount, completionPct) {
        var pctEl = document.getElementById("aq-header-readiness-pct");
        var countEl = document.getElementById("aq-header-gates-count");
        if (pctEl && typeof completionPct === "number") {
            pctEl.textContent = completionPct + "%";
            if (completionPct === 100) {
                pctEl.classList.add("is-complete");
            } else {
                pctEl.classList.remove("is-complete");
            }
        }
        if (countEl && typeof passedCount === "number") {
            countEl.textContent = passedCount + " من 5";
        }
    }

    /* ----------------------------------------------------------------------
       1. حاسبة مجموع درجات مشروع التخرج (القسم 13 — 100 درجة) في الخطوة 1
       ---------------------------------------------------------------------- */
    function initProjectMarksCalculator() {
        var tableBody = document.getElementById("aq-project-items-body");
        var addBtn = document.getElementById("aq-add-project-item-btn");
        var totalBadge = document.getElementById("aq-project-marks-total");
        if (!tableBody) {
            return;
        }

        function recalcMarks() {
            var inputs = tableBody.querySelectorAll("input[name='proj_item_marks']");
            var sum = 0;
            inputs.forEach(function (inp) {
                var val = parseFloat(inp.value);
                if (!isNaN(val) && val > 0) {
                    sum += val;
                }
            });
            if (totalBadge) {
                totalBadge.textContent = sum + " / 100 درجة";
                totalBadge.className = "aq-badge " + (
                    sum === 100 ? "aq-badge-success" : (sum === 0 ? "aq-badge-navy" : "aq-badge-warning")
                );
            }
        }

        tableBody.addEventListener("input", function (e) {
            if (e.target && e.target.name === "proj_item_marks") {
                recalcMarks();
            }
        });

        tableBody.addEventListener("click", function (e) {
            var delBtn = e.target.closest(".js-remove-proj-row");
            if (delBtn) {
                var row = delBtn.closest("tr");
                if (row && tableBody.querySelectorAll("tr").length > 1) {
                    row.remove();
                } else if (row) {
                    row.querySelectorAll("input").forEach(function (inp) { inp.value = ""; });
                }
                recalcMarks();
            }
        });

        if (addBtn) {
            addBtn.addEventListener("click", function () {
                var tr = document.createElement("tr");
                tr.innerHTML =
                    '<td><input type="text" name="proj_item_title" class="aq-input" placeholder="مثال: العرض والمناقشة العلمية..."></td>' +
                    '<td style="width:150px;"><input type="number" name="proj_item_marks" min="0" max="100" value="10" class="aq-input" style="text-align:center;"></td>' +
                    '<td style="width:90px; text-align:center;"><button type="button" class="aq-btn aq-btn-sm aq-btn-danger-ghost js-remove-proj-row">حذف</button></td>';
                tableBody.appendChild(tr);
                recalcMarks();
                var titleInput = tr.querySelector("input[name='proj_item_title']");
                if (titleInput) {
                    titleInput.focus();
                }
            });
        }

        recalcMarks();
    }

    /* ----------------------------------------------------------------------
       2. خريطة المنهج التفاعلية بالنقرة الواحدة (فارغ -> I -> M -> A) + الفلترة
       ---------------------------------------------------------------------- */
    function initCurriculumMap() {
        var table = document.getElementById("aq-cmap-table");
        if (!table) {
            return;
        }
        var apiUrl = table.getAttribute("data-api-url");

        table.addEventListener("click", function (e) {
            var btn = e.target.closest(".js-cmap-cell");
            if (!btn || btn.disabled) {
                return;
            }
            var courseId = parseInt(btn.getAttribute("data-course-id"), 10);
            var piloId = parseInt(btn.getAttribute("data-pilo-id"), 10);
            btn.disabled = true;

            postJson(apiUrl, { course_id: courseId, pilo_id: piloId })
                .then(function (data) {
                    if (data && data.ok) {
                        var code = data.code || "";
                        btn.setAttribute("data-level", code);
                        btn.textContent = code || "—";

                        var piloBadge = document.getElementById("pilo-mastery-" + data.pilo_id);
                        if (piloBadge && data.pilo_counts) {
                            var c = data.pilo_counts;
                            piloBadge.textContent = "I:" + c.I + " | M:" + c.M + " | A:" + c.A;
                            piloBadge.className = "aq-badge " + (
                                data.has_advanced ? "aq-badge-success" : "aq-badge-warning"
                            );
                        }
                        updateReadinessHeader(data.gates_passed_count, data.completion_percent);
                        showSaveToast("تم الحفظ تلقائياً ✓", "success");
                    }
                })
                .catch(function () {
                    showSaveToast("تعذر الحفظ، تحقق من الاتصال", "error");
                })
                .finally(function () {
                    btn.disabled = false;
                });
        });

        // فلترة المقررات حسب المستوى الدراسي أو البحث النصي
        var levelBtns = document.querySelectorAll(".js-cmap-level-filter");
        var searchInput = document.getElementById("aq-cmap-search");
        var activeLevel = "all";

        function applyCmapFilter() {
            var q = searchInput ? searchInput.value.trim().toLowerCase() : "";
            var rows = table.querySelectorAll("tbody tr[data-course-row]");
            rows.forEach(function (row) {
                var rowLvl = row.getAttribute("data-level-num") || "";
                var rowText = (row.getAttribute("data-search-text") || "").toLowerCase();
                var matchLvl = (activeLevel === "all") || (rowLvl === activeLevel);
                var matchSearch = !q || rowText.indexOf(q) !== -1;
                row.style.display = (matchLvl && matchSearch) ? "" : "none";
            });
        }

        levelBtns.forEach(function (b) {
            b.addEventListener("click", function () {
                levelBtns.forEach(function (x) { x.classList.remove("is-active"); });
                b.classList.add("is-active");
                activeLevel = b.getAttribute("data-level-filter") || "all";
                applyCmapFilter();
            });
        });

        if (searchInput) {
            searchInput.addEventListener("input", applyCmapFilter);
        }
    }

    /* ----------------------------------------------------------------------
       3. مصفوفات التقاطع التفاعلية بالنقرة الواحدة (PO×PILO، GA×PILO، والاستراتيجيات)
       ---------------------------------------------------------------------- */
    function initInteractiveMatrices() {
        // PO x PILO Matrix
        var poTable = document.getElementById("aq-po-pilo-matrix");
        if (poTable) {
            var poApi = poTable.getAttribute("data-api-url");
            poTable.addEventListener("click", function (e) {
                var btn = e.target.closest(".js-po-pilo-btn");
                if (!btn || btn.disabled) {
                    return;
                }
                btn.disabled = true;
                postJson(poApi, {
                    po_id: parseInt(btn.getAttribute("data-po-id"), 10),
                    pilo_id: parseInt(btn.getAttribute("data-pilo-id"), 10)
                }).then(function (data) {
                    if (data && data.ok) {
                        btn.classList.toggle("is-checked", !!data.mapped);
                        btn.textContent = data.mapped ? "✓" : "";
                        updateReadinessHeader(data.gates_passed_count, data.completion_percent);
                        showSaveToast("تم حفظ المواءمة ✓", "success");
                    }
                }).catch(function () {
                    showSaveToast("تعذر حفظ التغيير", "error");
                }).finally(function () {
                    btn.disabled = false;
                });
            });
        }

        // GA x PILO Matrix
        var gaTable = document.getElementById("aq-ga-pilo-matrix");
        if (gaTable) {
            var gaApi = gaTable.getAttribute("data-api-url");
            gaTable.addEventListener("click", function (e) {
                var btn = e.target.closest(".js-ga-pilo-btn");
                if (!btn || btn.disabled) {
                    return;
                }
                btn.disabled = true;
                postJson(gaApi, {
                    ga_id: parseInt(btn.getAttribute("data-ga-id"), 10),
                    pilo_id: parseInt(btn.getAttribute("data-pilo-id"), 10)
                }).then(function (data) {
                    if (data && data.ok) {
                        btn.classList.toggle("is-checked", !!data.mapped);
                        btn.textContent = data.mapped ? "✓" : "";
                        showSaveToast("تم حفظ ارتباط سمة الخريج ✓", "success");
                    }
                }).catch(function () {
                    showSaveToast("تعذر حفظ التغيير", "error");
                }).finally(function () {
                    btn.disabled = false;
                });
            });
        }

        // PILO x Strategies Chips
        var stratWrap = document.getElementById("aq-pilo-strategies-wrap");
        if (stratWrap) {
            var stratApi = stratWrap.getAttribute("data-api-url");
            stratWrap.addEventListener("click", function (e) {
                var chip = e.target.closest(".js-strategy-chip");
                if (!chip || chip.disabled) {
                    return;
                }
                chip.disabled = true;
                postJson(stratApi, {
                    pilo_id: parseInt(chip.getAttribute("data-pilo-id"), 10),
                    kind: chip.getAttribute("data-kind"),
                    strategy_id: parseInt(chip.getAttribute("data-strategy-id"), 10)
                }).then(function (data) {
                    if (data && data.ok) {
                        chip.classList.toggle("is-checked", !!data.checked);
                        var icon = chip.querySelector(".js-chip-icon");
                        if (icon) {
                            icon.textContent = data.checked ? "✓" : "+";
                        }
                        showSaveToast("تم حفظ الاستراتيجية ✓", "success");
                    }
                }).catch(function () {
                    showSaveToast("تعذر حفظ التغيير", "error");
                }).finally(function () {
                    chip.disabled = false;
                });
            });
        }
    }

    /* ----------------------------------------------------------------------
       4. الحفظ الفوري والبحث داخل بطاقات المقارنة المرجعية (POs / PILOs / Courses)
       ---------------------------------------------------------------------- */
    function initReferencePickers() {
        document.querySelectorAll(".js-instant-ref-checkbox").forEach(function (chk) {
            chk.addEventListener("change", function () {
                var apiUrl = chk.getAttribute("data-api-url");
                if (!apiUrl) {
                    return;
                }
                var labelRow = chk.closest(".aq-ref-check-item");
                postJson(apiUrl, {
                    kind: chk.getAttribute("data-kind"),
                    mapping_id: parseInt(chk.getAttribute("data-mapping-id"), 10),
                    ref_item_id: parseInt(chk.value, 10)
                }).then(function (data) {
                    if (data && data.ok) {
                        if (labelRow) {
                            labelRow.classList.toggle("is-selected", !!data.checked);
                        }
                        var badgeId = chk.getAttribute("data-counter-target");
                        if (badgeId) {
                            var badgeEl = document.getElementById(badgeId);
                            if (badgeEl) {
                                badgeEl.textContent = "مرتبط بـ (" + data.linked_count + ") مراجع";
                            }
                        }
                        showSaveToast("تم حفظ الربط المرجعي ✓", "success");
                    }
                }).catch(function () {
                    chk.checked = !chk.checked;
                    showSaveToast("تعذر حفظ الربط المرجعي", "error");
                });
            });
        });

        // فلتر البحث السريع داخل بطاقات المراجع أو قائمة المقررات
        document.querySelectorAll(".js-local-filter").forEach(function (input) {
            input.addEventListener("input", function () {
                var q = input.value.trim().toLowerCase();
                var targetSelector = input.getAttribute("data-filter-target");
                var container = targetSelector
                    ? document.querySelector(targetSelector)
                    : input.closest(".aq-ref-picker-box");
                if (!container) {
                    return;
                }
                container.querySelectorAll("[data-filter-item]").forEach(function (item) {
                    var txt = (item.textContent || "").toLowerCase();
                    item.style.display = (!q || txt.indexOf(q) !== -1) ? "" : "none";
                });
            });
        });

        // أزرار إظهار/إخفاء الصناديق المنسدلة (مثل اللصق الجماعي أو التعديل السريع)
        document.querySelectorAll("[data-toggle-panel]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var panelId = btn.getAttribute("data-toggle-panel");
                var panel = document.getElementById(panelId);
                if (panel) {
                    var isHidden = panel.style.display === "none" || panel.hidden;
                    panel.hidden = false;
                    panel.style.display = isHidden ? "block" : "none";
                }
            });
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
            initProjectMarksCalculator();
            initCurriculumMap();
            initInteractiveMatrices();
            initReferencePickers();
        });
    } else {
        initProjectMarksCalculator();
        initCurriculumMap();
        initInteractiveMatrices();
        initReferencePickers();
    }
})();
