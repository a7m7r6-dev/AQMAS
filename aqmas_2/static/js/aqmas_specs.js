/* ==========================================================================
   AQMAS Portal — محرك التفاعلات الفورية والتلميحات الإرشادية (Offline Vanilla JS)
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
        showSaveToast("جاري الحفظ...", "pending");
        return fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken(),
                "X-Requested-With": "XMLHttpRequest"
            },
            body: JSON.stringify(payload)
        }).then(function (resp) {
            return resp.json().then(function (data) {
                if (!resp.ok) {
                    var err = new Error((data && data.error) || ("HTTP " + resp.status));
                    err.serverMessage = data && data.error;
                    throw err;
                }
                return data;
            });
        });
    }

    function updateReadinessHeader(passedCount, completionPct) {
        var pctEl = document.getElementById("aq-header-readiness-pct");
        var countEl = document.getElementById("aq-header-gates-count");
        if (pctEl && typeof completionPct === "number") {
            pctEl.textContent = completionPct + "%";
            pctEl.classList.toggle("is-complete", completionPct === 100);
        }
        if (countEl && typeof passedCount === "number") {
            countEl.textContent = passedCount + "/5";
        }
    }

    function syncWorkflowUnlock(data) {
        if (!data || typeof data.workflow_next_unlocked !== "boolean") {
            return;
        }
        var nextBtnWrap = document.getElementById("aq-next-step-wrap");
        if (nextBtnWrap) {
            var nextUrl = data.workflow_next_url || nextBtnWrap.getAttribute("data-next-url") || "";
            var nextLabel = nextBtnWrap.getAttribute("data-next-label") || "المرحلة التالية";
            var lockReason = data.workflow_next_lock_reason || "أكمل متطلبات المرحلة الحالية أولاً.";
            if (data.workflow_next_unlocked && nextUrl) {
                nextBtnWrap.innerHTML =
                    '<a href="' + nextUrl + '" class="aq-btn aq-btn-primary">' + nextLabel + ' &larr;</a>';
            } else {
                nextBtnWrap.innerHTML =
                    '<span class="aq-btn aq-btn-locked" tabindex="0" data-tip="' +
                    lockReason.replace(/"/g, "&quot;") + '">' +
                    '🔒 ' + nextLabel + '</span>';
            }
        }
        var reqStrip = document.getElementById("aq-step-req-strip");
        if (reqStrip && typeof data.current_step_done === "boolean") {
            reqStrip.style.display = data.current_step_done ? "none" : "";
        }
        var activeStepEl = document.querySelector(".aq-step-item.is-active");
        if (activeStepEl && typeof data.current_step_done === "boolean") {
            activeStepEl.classList.toggle("is-done", data.current_step_done);
            var activeNumEl = activeStepEl.querySelector(".aq-step-num");
            if (activeNumEl) {
                activeNumEl.textContent = data.current_step_done
                    ? "✓"
                    : (activeStepEl.getAttribute("data-stepper-num") || activeNumEl.textContent);
            }
        }
        [data.step4_tabs_done, data.step5_tabs_done].forEach(function (tabMap) {
            if (!tabMap || typeof tabMap !== "object") {
                return;
            }
            Object.keys(tabMap).forEach(function (tabKey) {
                var dot = document.querySelector('[data-subtab-dot="' + tabKey + '"]');
                if (dot) {
                    dot.classList.toggle("is-done", !!tabMap[tabKey]);
                }
            });
        });
        if (data.workflow_next_step) {
            var stepEl = document.querySelector('[data-stepper-num="' + data.workflow_next_step + '"]');
            if (stepEl) {
                var titleTxt = stepEl.getAttribute("data-step-title") || "";
                if (data.workflow_next_unlocked && stepEl.classList.contains("is-locked")) {
                    var a = document.createElement("a");
                    a.href = data.workflow_next_url;
                    a.className = "aq-step-item";
                    a.setAttribute("data-stepper-num", String(data.workflow_next_step));
                    a.setAttribute("data-step-title", titleTxt);
                    a.innerHTML =
                        '<span class="aq-step-num">' + data.workflow_next_step + '</span>' +
                        '<span class="aq-step-title">' + titleTxt + '</span>';
                    stepEl.parentNode.replaceChild(a, stepEl);
                } else if (!data.workflow_next_unlocked && !stepEl.classList.contains("is-locked")) {
                    var sp = document.createElement("span");
                    sp.className = "aq-step-item is-locked";
                    sp.tabIndex = 0;
                    sp.setAttribute("aria-disabled", "true");
                    sp.setAttribute("data-stepper-num", String(data.workflow_next_step));
                    sp.setAttribute("data-step-title", titleTxt);
                    sp.setAttribute("data-tip", lockReason);
                    sp.innerHTML =
                        '<span class="aq-step-num" aria-hidden="true">🔒</span>' +
                        '<span class="aq-step-title">' + titleTxt + '</span>';
                    stepEl.parentNode.replaceChild(sp, stepEl);
                }
            }
        }
    }

    /* ----------------------------------------------------------------------
       1. محرك الدليل الإرشادي العائم عند التأشير بالماوس أو التركيز (Tooltips)
       ---------------------------------------------------------------------- */
    function initTooltips() {
        var tipEl = document.createElement("div");
        tipEl.id = "aq-floating-tooltip";
        tipEl.className = "aq-floating-tooltip";
        tipEl.setAttribute("role", "tooltip");
        document.body.appendChild(tipEl);

        var activeTrigger = null;

        function positionTooltip(target) {
            var rect = target.getBoundingClientRect();
            tipEl.style.left = "0px";
            tipEl.style.top = "0px";
            var tipRect = tipEl.getBoundingClientRect();
            var gap = 8;

            var top = rect.top - tipRect.height - gap;
            if (top < 10) {
                top = rect.bottom + gap;
            }
            var left = rect.left + (rect.width / 2) - (tipRect.width / 2);
            var maxLeft = window.innerWidth - tipRect.width - 12;
            if (left < 12) {
                left = 12;
            } else if (left > maxLeft) {
                left = Math.max(12, maxLeft);
            }
            tipEl.style.top = Math.round(top) + "px";
            tipEl.style.left = Math.round(left) + "px";
        }

        function showTip(target) {
            var text = target && target.getAttribute("data-tip");
            if (!text) {
                return;
            }
            activeTrigger = target;
            tipEl.textContent = text;
            tipEl.classList.add("is-visible");
            positionTooltip(target);
        }

        function hideTip() {
            activeTrigger = null;
            tipEl.classList.remove("is-visible");
        }

        document.addEventListener("mouseover", function (e) {
            var trigger = e.target.closest("[data-tip]");
            if (trigger) {
                showTip(trigger);
            }
        });

        document.addEventListener("mouseout", function (e) {
            if (!activeTrigger) {
                return;
            }
            var leaving = e.target.closest("[data-tip]");
            if (leaving && (!e.relatedTarget || !leaving.contains(e.relatedTarget))) {
                hideTip();
            }
        });

        document.addEventListener("focusin", function (e) {
            var trigger = e.target.closest("[data-tip]");
            if (trigger) {
                showTip(trigger);
            }
        });

        document.addEventListener("focusout", function (e) {
            if (activeTrigger && e.target.closest("[data-tip]") === activeTrigger) {
                hideTip();
            }
        });

        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape") {
                hideTip();
            }
        });

        window.addEventListener("scroll", hideTip, { passive: true });
    }

    /* ----------------------------------------------------------------------
       2. النوافذ المنبثقة والقوائم المنسدلة (Modals & Dropdown Menus)
       ---------------------------------------------------------------------- */
    function initModalsAndMenus() {
        document.querySelectorAll("[data-open-modal]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var id = btn.getAttribute("data-open-modal");
                var modal = document.getElementById(id);
                if (modal) {
                    modal.classList.add("is-open");
                    var firstInput = modal.querySelector("input:not([type='hidden']), select, textarea");
                    if (firstInput) {
                        firstInput.focus();
                    }
                }
            });
        });

        document.querySelectorAll("[data-close-modal]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var modal = btn.closest(".aq-modal-backdrop");
                if (modal) {
                    modal.classList.remove("is-open");
                }
            });
        });

        document.querySelectorAll(".aq-modal-backdrop").forEach(function (backdrop) {
            backdrop.addEventListener("click", function (e) {
                if (e.target === backdrop) {
                    backdrop.classList.remove("is-open");
                }
            });
        });

        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape") {
                document.querySelectorAll(".aq-modal-backdrop.is-open").forEach(function (m) {
                    m.classList.remove("is-open");
                });
                document.querySelectorAll("details.aq-menu[open]").forEach(function (d) {
                    d.removeAttribute("open");
                });
            }
        });

        document.addEventListener("click", function (e) {
            document.querySelectorAll("details.aq-menu[open]").forEach(function (d) {
                if (!d.contains(e.target)) {
                    d.removeAttribute("open");
                }
            });
        });
    }

    /* ----------------------------------------------------------------------
       3. حاسبة مجموع درجات مشروع التخرج (المرحلة 1 — 100 درجة)
       ---------------------------------------------------------------------- */
    function initProjectMarksCalculator() {
        var tableBody = document.getElementById("aq-project-items-body");
        var addBtn = document.getElementById("aq-add-project-item-btn");
        var totalBadge = document.getElementById("aq-project-marks-total");
        var emptyRow = document.getElementById("aq-project-empty-row");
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
                totalBadge.textContent = sum + " / 100";
                totalBadge.className = "aq-badge " + (
                    sum === 100 ? "aq-badge-success" : (sum === 0 ? "aq-badge-navy" : "aq-badge-warning")
                );
            }
            if (emptyRow) {
                var hasRows = tableBody.querySelectorAll("tr.js-proj-row").length > 0;
                emptyRow.style.display = hasRows ? "none" : "";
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
                if (row) {
                    row.remove();
                }
                recalcMarks();
            }
        });

        if (addBtn) {
            addBtn.addEventListener("click", function () {
                var tr = document.createElement("tr");
                tr.className = "js-proj-row";
                tr.innerHTML =
                    '<td><input type="text" name="proj_item_title" class="aq-input" placeholder="بند التقييم..."></td>' +
                    '<td style="width:130px;"><input type="number" name="proj_item_marks" min="0" max="100" class="aq-input" style="text-align:center;" placeholder="الدرجة..."></td>' +
                    '<td style="width:80px; text-align:center;"><button type="button" class="aq-btn aq-btn-sm aq-btn-danger-ghost js-remove-proj-row">حذف</button></td>';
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
       4. خريطة المنهج التفاعلية (فارغ -> I -> P -> M/A) + الفلترة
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

            postJson(apiUrl, {
                course_linking_id: courseId,
                lol_id: piloId,
                course_id: courseId,
                pilo_id: piloId
            })
                .then(function (data) {
                    if (data && data.ok) {
                        var code = data.code || "";
                        btn.setAttribute("data-level", code);
                        btn.textContent = code || "—";

                        var piloBadge = document.getElementById("pilo-mastery-" + data.pilo_id);
                        if (piloBadge && data.pilo_counts) {
                            var c = data.pilo_counts;
                            var pCnt = typeof c.P === "number" ? c.P : (c.M || 0);
                            var maCnt = typeof c.MA === "number" ? c.MA : (c.A || 0);
                            piloBadge.textContent = "I:" + c.I + " | P:" + pCnt + " | M/A:" + maCnt;
                            piloBadge.className = "aq-badge " + (
                                data.has_advanced ? "aq-badge-success" : "aq-badge-warning"
                            );
                        }
                        updateReadinessHeader(data.gates_passed_count, data.completion_percent);
                        syncWorkflowUnlock(data);
                        showSaveToast("تم الحفظ ✓", "success");
                    }
                })
                .catch(function (err) {
                    showSaveToast((err && err.serverMessage) || "تعذر الحفظ", "error");
                })
                .finally(function () {
                    btn.disabled = false;
                });
        });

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
       5. المصفوفات التفاعلية (PO×PILO، GA×PILO، وطرق التدريس والتقييم)
       ---------------------------------------------------------------------- */
    function initInteractiveMatrices() {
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
                        syncWorkflowUnlock(data);
                        showSaveToast("تم الحفظ ✓", "success");
                    }
                }).catch(function (err) {
                    showSaveToast((err && err.serverMessage) || "تعذر الحفظ", "error");
                }).finally(function () {
                    btn.disabled = false;
                });
            });
        }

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
                        syncWorkflowUnlock(data);
                        showSaveToast("تم الحفظ ✓", "success");
                    }
                }).catch(function (err) {
                    showSaveToast((err && err.serverMessage) || "تعذر الحفظ", "error");
                }).finally(function () {
                    btn.disabled = false;
                });
            });
        }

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
                        syncWorkflowUnlock(data);
                        showSaveToast("تم الحفظ ✓", "success");
                    }
                }).catch(function (err) {
                    showSaveToast((err && err.serverMessage) || "تعذر الحفظ", "error");
                }).finally(function () {
                    chip.disabled = false;
                });
            });
        }
    }

    /* ----------------------------------------------------------------------
       6. الحفظ الفوري للربط المرجعي والبحث واللوحات القابلة للطي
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
                                badgeEl.textContent = "مرتبط (" + data.linked_count + ")";
                            }
                        }
                        if (typeof data.is_consumed === "boolean" && data.ref_item_id) {
                            var kind = chk.getAttribute("data-kind") || "";
                            var topSelector = '[data-ref-kind="' + kind + '"][data-ref-item-id="' + data.ref_item_id + '"]';
                            document.querySelectorAll(topSelector).forEach(function (topLabel) {
                                if (data.is_consumed) {
                                    topLabel.classList.add("is-consumed-item", "is-consumed-hidden");
                                    topLabel.setAttribute("data-consumed", "1");
                                } else {
                                    topLabel.classList.remove("is-consumed-item", "is-consumed-hidden");
                                    topLabel.removeAttribute("data-consumed");
                                    var tag = topLabel.querySelector(".aq-consumed-tag");
                                    if (tag) {
                                        tag.remove();
                                    }
                                }
                                var colBox = topLabel.closest(".aq-col-picker-list");
                                if (colBox) {
                                    var remaining = colBox.querySelectorAll("[data-filter-item]:not([data-consumed='1'])").length;
                                    var emptyNote = colBox.querySelector(".js-all-consumed-note");
                                    if (emptyNote) {
                                        emptyNote.style.display = remaining === 0 ? "" : "none";
                                    }
                                    var tdEl = topLabel.closest("td");
                                    var tblEl = topLabel.closest("table");
                                    if (tdEl && tblEl) {
                                        var thSub = tblEl.querySelectorAll("thead th")[tdEl.cellIndex];
                                        var subEl = thSub ? thSub.querySelector(".aq-align-th-sub") : null;
                                        if (subEl) {
                                            subEl.textContent = "متاح: " + remaining;
                                        }
                                    }
                                }
                            });
                            var poolConfig = {
                                course_ref: {
                                    availId: "aq-pool-course-avail",
                                    usedId: "aq-pool-course-used",
                                    availPrefix: "مرجعي متاح: ",
                                    usedPrefix: "مواءَم سابقاً (مخفي): "
                                },
                                po_ref: {
                                    availId: "aq-pool-po-avail",
                                    usedId: "aq-pool-po-used",
                                    availPrefix: "متاح للمواءمة: ",
                                    usedPrefix: "تمت مواءمتها (مخفية): "
                                },
                                pilo_ref: {
                                    availId: "aq-pool-pilo-avail",
                                    usedId: "aq-pool-pilo-used",
                                    availPrefix: "متاح للمواءمة: ",
                                    usedPrefix: "مواءَمة سابقاً (مخفية): "
                                }
                            };
                            var cfg = poolConfig[kind];
                            if (cfg) {
                                var av = document.getElementById(cfg.availId);
                                var us = document.getElementById(cfg.usedId);
                                if (av && typeof data.pool_available === "number") {
                                    av.textContent = cfg.availPrefix + data.pool_available;
                                }
                                if (us && typeof data.pool_used === "number") {
                                    us.textContent = cfg.usedPrefix + data.pool_used;
                                }
                            }
                        }
                        showSaveToast("تم الحفظ ✓", "success");
                    }
                }).catch(function (err) {
                    chk.checked = !chk.checked;
                    showSaveToast((err && err.serverMessage) || "تعذر الحفظ", "error");
                });
            });
        });

        document.querySelectorAll(".js-local-filter").forEach(function (input) {
            input.addEventListener("input", function () {
                var q = input.value.trim().toLowerCase();
                var targetSelector = input.getAttribute("data-filter-target");
                var container = targetSelector
                    ? document.querySelector(targetSelector)
                    : input.closest(".aq-ref-picker-box, .aq-col-picker");
                if (!container) {
                    return;
                }
                container.querySelectorAll("[data-filter-item]").forEach(function (item) {
                    var txt = (item.textContent || "").toLowerCase();
                    item.style.display = (!q || txt.indexOf(q) !== -1) ? "" : "none";
                });
            });
        });

        document.querySelectorAll("[data-toggle-panel]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var panelId = btn.getAttribute("data-toggle-panel");
                var panel = document.getElementById(panelId);
                if (panel) {
                    var isHidden = window.getComputedStyle(panel).display === "none" || panel.hidden;
                    panel.hidden = false;
                    var openDisp = panel.tagName === "TR" ? "table-row" : "block";
                    panel.style.display = isHidden ? openDisp : "none";
                }
            });
        });
    }

    /* ----------------------------------------------------------------------
       7. المحرر النصي المنسق للتقرير المرجعي (WYSIWYG + Image Upload)
       ---------------------------------------------------------------------- */
    function initAnnex1RichEditor() {
        var editor = document.getElementById("aq-annex1-editor");
        var toolbar = document.getElementById("aq-annex1-toolbar");
        var hiddenInput = document.getElementById("aq-annex1-hidden-input");
        var form = document.getElementById("aq-annex1-rich-form");
        if (!editor || !toolbar || !hiddenInput || !form) {
            return;
        }
        var uploadUrl = toolbar.getAttribute("data-upload-url");
        var selectedImg = null;

        function isEditorLocked() {
            return editor.getAttribute("contenteditable") === "false" || !!editor.closest("[data-spec-locked='1']");
        }

        function syncHidden() {
            hiddenInput.value = editor.innerHTML;
        }

        editor.addEventListener("input", syncHidden);
        form.addEventListener("submit", function () {
            if (selectedImg) {
                selectedImg.classList.remove("is-selected-img");
            }
            syncHidden();
        });

        editor.addEventListener("click", function (e) {
            if (isEditorLocked()) {
                return;
            }
            if (selectedImg) {
                selectedImg.classList.remove("is-selected-img");
                selectedImg = null;
            }
            if (e.target && e.target.tagName === "IMG") {
                selectedImg = e.target;
                selectedImg.classList.add("is-selected-img");
            }
        });

        toolbar.querySelectorAll("[data-rt-cmd]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                if (isEditorLocked()) {
                    return;
                }
                var cmd = btn.getAttribute("data-rt-cmd");
                editor.focus();
                document.execCommand(cmd, false, null);
                syncHidden();
            });
        });

        var blockSelect = toolbar.querySelector(".js-rt-block");
        if (blockSelect) {
            blockSelect.addEventListener("change", function () {
                if (isEditorLocked()) {
                    return;
                }
                editor.focus();
                document.execCommand("formatBlock", false, blockSelect.value);
                syncHidden();
            });
        }

        var colorInput = toolbar.querySelector(".js-rt-color");
        if (colorInput) {
            colorInput.addEventListener("input", function () {
                if (isEditorLocked()) {
                    return;
                }
                editor.focus();
                document.execCommand("foreColor", false, colorInput.value);
                syncHidden();
            });
        }

        toolbar.querySelectorAll(".js-rt-dir").forEach(function (btn) {
            btn.addEventListener("click", function () {
                if (isEditorLocked()) {
                    return;
                }
                var dir = btn.getAttribute("data-dir");
                editor.focus();
                var sel = window.getSelection();
                if (sel && sel.anchorNode) {
                    var el = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
                    while (el && el !== editor && !/^(P|DIV|H1|H2|H3|H4|LI|BLOCKQUOTE|TD|TH)$/.test(el.tagName)) {
                        el = el.parentElement;
                    }
                    if (el && el !== editor) {
                        el.setAttribute("dir", dir);
                        el.style.textAlign = dir === "ltr" ? "left" : "right";
                    } else {
                        editor.setAttribute("dir", dir);
                    }
                }
                syncHidden();
            });
        });

        var tableBtn = toolbar.querySelector(".js-rt-table");
        if (tableBtn) {
            tableBtn.addEventListener("click", function () {
                if (isEditorLocked()) {
                    return;
                }
                editor.focus();
                var html =
                    '<table><thead><tr><th>&nbsp;</th><th>&nbsp;</th><th>&nbsp;</th></tr></thead>' +
                    '<tbody><tr><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td></tr>' +
                    '<tr><td>&nbsp;</td><td>&nbsp;</td><td>&nbsp;</td></tr></tbody></table><p><br></p>';
                document.execCommand("insertHTML", false, html);
                syncHidden();
            });
        }

        toolbar.querySelectorAll(".js-rt-img-size").forEach(function (btn) {
            btn.addEventListener("click", function () {
                if (isEditorLocked()) {
                    return;
                }
                var w = btn.getAttribute("data-width");
                var target = selectedImg || editor.querySelector("img:last-of-type");
                if (target) {
                    target.style.width = w;
                    target.setAttribute("width", w);
                    syncHidden();
                    showSaveToast("تم ضبط عرض الصورة إلى " + w, "success");
                }
            });
        });

        function uploadAndInsertImage(file) {
            if (!file || !uploadUrl || isEditorLocked()) {
                return;
            }
            var fd = new FormData();
            fd.append("image", file);
            showSaveToast("جاري رفع الصورة...", "pending");
            fetch(uploadUrl, {
                method: "POST",
                headers: {
                    "X-CSRFToken": getCsrfToken(),
                    "X-Requested-With": "XMLHttpRequest"
                },
                body: fd
            })
                .then(function (r) { return r.json(); })
                .then(function (data) {
                    if (data && data.ok && data.url) {
                        editor.focus();
                        document.execCommand(
                            "insertHTML",
                            false,
                            '<p style="text-align:center;"><img src="' + data.url + '" alt="صورة مرجعية" style="width:85%;"></p><p><br></p>'
                        );
                        syncHidden();
                        showSaveToast("تم إدراج الصورة ✓", "success");
                    } else {
                        showSaveToast((data && data.error) || "تعذر رفع الصورة", "error");
                    }
                })
                .catch(function () {
                    showSaveToast("تعذر رفع الصورة", "error");
                });
        }

        var imgInput = document.getElementById("aq-rt-image-input");
        if (imgInput) {
            imgInput.addEventListener("change", function () {
                if (imgInput.files && imgInput.files[0]) {
                    uploadAndInsertImage(imgInput.files[0]);
                    imgInput.value = "";
                }
            });
        }

        editor.addEventListener("paste", function (e) {
            if (isEditorLocked()) {
                e.preventDefault();
                return;
            }
            var items = e.clipboardData && e.clipboardData.items;
            if (!items) {
                return;
            }
            for (var i = 0; i < items.length; i++) {
                if (items[i].type && items[i].type.indexOf("image/") === 0) {
                    e.preventDefault();
                    uploadAndInsertImage(items[i].getAsFile());
                    return;
                }
            }
        });
    }

    /* ----------------------------------------------------------------------
       8. المواءمة والصياغة، إظهار العناصر المستخدمة، وحاسبة الساعات
       ---------------------------------------------------------------------- */
    function initSynthesisWorkbench() {
        document.querySelectorAll("[data-synth-form]").forEach(function (form) {
            var previewSel = form.getAttribute("data-preview-target");
            var previewBox = previewSel ? document.querySelector(previewSel) : null;
            var countEl = previewBox ? previewBox.querySelector(".js-preview-count") : null;
            var listEl = previewBox ? previewBox.querySelector(".js-preview-list") : null;

            function refreshPreview() {
                if (!previewBox || !listEl) {
                    return;
                }
                var checked = form.querySelectorAll(".js-synth-checkbox:checked");
                listEl.innerHTML = "";
                if (countEl) {
                    countEl.textContent = String(checked.length);
                }
                if (checked.length === 0) {
                    previewBox.style.display = "none";
                    return;
                }
                previewBox.style.display = "block";
                checked.forEach(function (chk) {
                    var chip = document.createElement("span");
                    chip.className = "aq-synth-chip";
                    chip.textContent = chk.getAttribute("data-preview-label") || chk.value;
                    listEl.appendChild(chip);
                });
            }

            form.addEventListener("change", function (e) {
                if (e.target && e.target.classList.contains("js-synth-checkbox")) {
                    var row = e.target.closest(".aq-ref-check-item");
                    if (row) {
                        row.classList.toggle("is-selected", e.target.checked);
                    }
                    refreshPreview();
                }
            });
            refreshPreview();
        });

        document.addEventListener("change", function (e) {
            if (e.target && e.target.classList.contains("js-synth-checkbox")) {
                var row = e.target.closest(".aq-ref-check-item");
                if (row) {
                    row.classList.toggle("is-selected", e.target.checked);
                }
            }
        });

        document.addEventListener("input", function (e) {
            if (e.target && e.target.classList.contains("js-code-prefix-inp")) {
                var clean = (e.target.value || "").replace(/[^A-Za-z]/g, "").toUpperCase().slice(0, 6);
                if (e.target.value !== clean) {
                    e.target.value = clean;
                }
            }
        });

        var planRows = Array.prototype.slice.call(document.querySelectorAll(".js-plan-course-row"));

        function syncAllElectiveParentSelects() {
            if (!planRows.length) {
                return;
            }
            var activeSlots = [];
            planRows.forEach(function (r) {
                var em = r.querySelector(".js-plan-emode");
                if (em && em.value === "plan_slot") {
                    var clId = r.getAttribute("data-cl-id") || "";
                    var pfx = ((r.querySelector(".js-code-prefix-inp") || {}).value || "").trim().toUpperCase();
                    var sfx = ((r.querySelector(".js-code-suffix-val") || {}).textContent || "").trim();
                    var cname = (r.getAttribute("data-cl-name") || "").trim();
                    if (!cname) {
                        var titleDiv = r.querySelector("td > div");
                        cname = titleDiv ? titleDiv.textContent.trim().slice(0, 20) : "";
                    }
                    var codeStr = (pfx + sfx).trim();
                    activeSlots.push({
                        id: clId,
                        label: codeStr ? (codeStr + " — " + cname) : cname
                    });
                }
            });
            planRows.forEach(function (r) {
                var parentSel = r.querySelector(".js-plan-parent-elec");
                if (!parentSel) {
                    return;
                }
                var selfId = r.getAttribute("data-cl-id") || "";
                var prevVal = parentSel.value || "";
                var placeholder = (parentSel.options[0] && parentSel.options[0].value === "")
                    ? parentSel.options[0].textContent
                    : "— اختر الخانة الاختيارية الأب —";
                parentSel.innerHTML = "";
                var opt0 = document.createElement("option");
                opt0.value = "";
                opt0.textContent = placeholder;
                parentSel.appendChild(opt0);
                var foundPrev = false;
                activeSlots.forEach(function (slot) {
                    if (slot.id === selfId) {
                        return;
                    }
                    var opt = document.createElement("option");
                    opt.value = slot.id;
                    opt.textContent = slot.label;
                    if (slot.id === prevVal) {
                        opt.selected = true;
                        foundPrev = true;
                    }
                    parentSel.appendChild(opt);
                });
                if (!foundPrev) {
                    parentSel.value = "";
                }
            });
        }

        planRows.forEach(function (row) {
            var lvlSel = row.querySelector(".js-plan-lvl");
            var semSel = row.querySelector(".js-plan-sem");
            var domSel = row.querySelector(".js-plan-dom");
            var ordInp = row.querySelector(".js-plan-ord");
            var emodeSel = row.querySelector(".js-plan-emode");
            var ctypeSel = row.querySelector(".js-plan-ctype");
            var parentSel = row.querySelector(".js-plan-parent-elec");
            var suffixEl = row.querySelector(".js-code-suffix-val");
            var prefixInp = row.querySelector(".js-code-prefix-inp");

            function syncPlanRow(triggerSlotsSync) {
                var lvl = (lvlSel && lvlSel.value) || "1";
                var sem = (semSel && semSel.value) || "1";
                var ord = (ordInp && ordInp.value) || "1";
                var emode = (emodeSel && emodeSel.value) || "not_elective";
                var domCode = "0";
                if (emode === "plan_slot") {
                    domCode = "E";
                } else if (domSel && domSel.selectedOptions && domSel.selectedOptions[0]) {
                    domCode = domSel.selectedOptions[0].getAttribute("data-theme-code") || "0";
                }
                if (suffixEl) {
                    suffixEl.textContent = String(lvl) + String(sem) + String(domCode) + String(ord);
                }
                if (parentSel) {
                    parentSel.style.display = emode === "elective_option" ? "" : "none";
                }
                if (ctypeSel && (emode === "plan_slot" || emode === "elective_option")) {
                    ctypeSel.value = "elective";
                }
                if (triggerSlotsSync) {
                    syncAllElectiveParentSelects();
                }
            }

            [lvlSel, semSel, domSel, ordInp, emodeSel, prefixInp].forEach(function (el) {
                if (el) {
                    el.addEventListener("change", function () { syncPlanRow(true); });
                    el.addEventListener("input", function () { syncPlanRow(true); });
                }
            });
            syncPlanRow(false);
        });
        syncAllElectiveParentSelects();

        document.querySelectorAll(".js-toggle-consumed").forEach(function (btn) {
            var showing = false;
            var initialText = btn.textContent.trim();
            btn.addEventListener("click", function () {
                var targetSel = btn.getAttribute("data-target");
                var container = targetSel ? document.querySelector(targetSel) : null;
                if (!container) {
                    return;
                }
                showing = !showing;
                container.querySelectorAll("[data-consumed='1']").forEach(function (el) {
                    el.classList.toggle("is-consumed-hidden", !showing);
                });
                container.querySelectorAll(".js-all-consumed-note").forEach(function (note) {
                    note.style.display = showing ? "none" : "";
                });
                btn.textContent = showing ? "إخفاء المستخدمة" : initialText;
            });
        });

        document.querySelectorAll(".js-hours-calc-group").forEach(function (grp) {
            var fieldWrap = grp.closest(".aq-field");
            var badge = fieldWrap ? fieldWrap.querySelector(".js-calc-ch-badge") : null;
            if (!badge) {
                return;
            }
            function recalc() {
                var l = parseFloat((grp.querySelector(".js-h-lec") || {}).value) || 0;
                var p = parseFloat((grp.querySelector(".js-h-prac") || {}).value) || 0;
                var t = parseFloat((grp.querySelector(".js-h-tut") || {}).value) || 0;
                var tr = parseFloat((grp.querySelector(".js-h-trn") || {}).value) || 0;
                var ch = l + p / 2 + t / 2 + tr / 3;
                badge.textContent = Number.isInteger(ch) ? String(ch) : ch.toFixed(2).replace(/\.?0+$/, "");
            }
            grp.addEventListener("input", recalc);
            recalc();
        });

        document.querySelectorAll(".js-plan-hours-group").forEach(function (grp) {
            var row = grp.closest(".js-plan-course-row");
            var badge = row ? row.querySelector(".js-plan-ch-val") : null;
            if (!badge) {
                return;
            }
            var initialChText = (badge.getAttribute("data-initial-ch") || badge.textContent || "").trim();
            function recalcRow(isInitial) {
                var l = parseFloat((grp.querySelector(".js-h-lec") || {}).value) || 0;
                var p = parseFloat((grp.querySelector(".js-h-prac") || {}).value) || 0;
                var t = parseFloat((grp.querySelector(".js-h-tut") || {}).value) || 0;
                var tr = parseFloat((grp.querySelector(".js-h-trn") || {}).value) || 0;
                if (isInitial && l === 0 && p === 0 && t === 0 && tr === 0 && initialChText && initialChText !== "0") {
                    badge.textContent = initialChText;
                    return;
                }
                var ch = l + p / 2 + t / 2 + tr / 3;
                badge.textContent = Number.isInteger(ch) ? String(ch) : ch.toFixed(2).replace(/\.?0+$/, "");
            }
            grp.addEventListener("input", function () { recalcRow(false); });
            recalcRow(true);
        });

        document.querySelectorAll(".js-elective-mode-select").forEach(function (sel) {
            var wrapSel = sel.getAttribute("data-parent-wrap");
            var wrap = wrapSel ? document.querySelector(wrapSel) : null;
            if (!wrap) {
                return;
            }
            function syncElectiveParent() {
                wrap.style.display = sel.value === "elective_option" ? "" : "none";
            }
            sel.addEventListener("change", syncElectiveParent);
            syncElectiveParent();
        });
    }

    /* ----------------------------------------------------------------------
       9. إقفال حقول المعالج عند إرسال التوصيف للمراجعة أو اعتماده
       ---------------------------------------------------------------------- */
    function initSpecLockUI() {
        var lockedWrap = document.querySelector("[data-spec-locked='1']");
        if (!lockedWrap) {
            return;
        }
        lockedWrap.querySelectorAll("input, select, textarea").forEach(function (el) {
            if (el.type === "hidden" || el.classList.contains("js-local-filter") || el.id === "aq-cmap-search") {
                return;
            }
            el.disabled = true;
        });
        lockedWrap.querySelectorAll(
            "button[type='submit'], [data-open-modal], .js-cmap-cell, .js-po-pilo-btn, .js-ga-pilo-btn, .js-strategy-chip, .js-instant-ref-checkbox, .js-remove-proj-row, #aq-add-project-item-btn, .aq-richtext-toolbar button, .aq-richtext-toolbar select, .aq-richtext-toolbar input"
        ).forEach(function (btn) {
            btn.disabled = true;
        });
        lockedWrap.querySelectorAll("#aq-annex1-editor, [contenteditable='true']").forEach(function (ed) {
            ed.setAttribute("contenteditable", "false");
            ed.setAttribute("aria-readonly", "true");
        });
        lockedWrap.querySelectorAll(".aq-richtext-toolbar label.aq-rt-btn").forEach(function (lbl) {
            lbl.style.pointerEvents = "none";
            lbl.style.opacity = "0.55";
        });
    }

    /* ----------------------------------------------------------------------
       10. منصة المراجع الأكاديمي (صف واحد + حفظ تلقائي + تصفية أكاديمية)
       ---------------------------------------------------------------------- */
    function initReviewerWorkbench() {
        var wb = document.getElementById("aq-reviewer-workbench");
        if (!wb) {
            return;
        }

        var activeSec = "all";
        var activeCriteria = "all";

        function applyFilters() {
            document.querySelectorAll(".js-rev-section").forEach(function (secEl) {
                var key = secEl.getAttribute("data-sec-key") || "";
                var secVisible = (activeSec === "all") || (key === activeSec);
                if (!secVisible) {
                    secEl.style.display = "none";
                    return;
                }
                var anyItemVisible = false;
                var items = secEl.querySelectorAll("[data-rev-item]");
                items.forEach(function (itemEl) {
                    var hasNeg = itemEl.getAttribute("data-has-negative") === "1";
                    var clarity = itemEl.getAttribute("data-clarity") || "";
                    var approp = itemEl.getAttribute("data-appropriateness") || "";
                    var meas = itemEl.getAttribute("data-measurability") || "";
                    var hasNote = itemEl.getAttribute("data-has-note") === "1";
                    var match = true;
                    if (activeCriteria === "negative") {
                        match = hasNeg;
                    } else if (activeCriteria === "unclear") {
                        match = clarity === "unclear";
                    } else if (activeCriteria === "inappropriate") {
                        match = approp === "inappropriate";
                    } else if (activeCriteria === "unrealistic") {
                        match = meas === "unrealistic";
                    } else if (activeCriteria === "has_note") {
                        match = hasNote;
                    }
                    itemEl.style.display = match ? "" : "none";
                    if (match) {
                        anyItemVisible = true;
                    }
                });
                if (activeCriteria === "all" || items.length === 0) {
                    secEl.style.display = "";
                } else {
                    secEl.style.display = anyItemVisible ? "" : "none";
                }
            });
        }

        document.querySelectorAll(".js-rev-sec-tab").forEach(function (btn) {
            btn.addEventListener("click", function () {
                document.querySelectorAll(".js-rev-sec-tab").forEach(function (b) {
                    b.classList.remove("is-active");
                });
                btn.classList.add("is-active");
                activeSec = btn.getAttribute("data-rev-sec") || "all";
                applyFilters();
            });
        });

        var filterBar = document.getElementById("aq-criteria-filter-bar");
        if (filterBar) {
            filterBar.addEventListener("click", function (e) {
                var btn = e.target.closest(".js-criteria-filter");
                if (!btn) {
                    return;
                }
                filterBar.querySelectorAll(".js-criteria-filter").forEach(function (b) {
                    b.classList.remove("is-active");
                });
                btn.classList.add("is-active");
                activeCriteria = btn.getAttribute("data-criteria-filter") || "all";
                applyFilters();
            });
        }

        function saveEvalRow(row) {
            var apiUrl = row.getAttribute("data-api-url");
            var ctId = parseInt(row.getAttribute("data-ct-id"), 10);
            var objId = parseInt(row.getAttribute("data-obj-id"), 10);
            var saveBtn = row.querySelector(".js-save-review-btn");
            if (!apiUrl || !ctId || !objId) {
                return;
            }
            var clarityVal = (row.querySelector(".js-eval-clarity") || {}).value;
            var appropVal = (row.querySelector(".js-eval-appropriateness") || {}).value;
            var measVal = (row.querySelector(".js-eval-measurability") || {}).value;
            var noteText = (row.querySelector(".js-eval-note") || {}).value || "";

            if (saveBtn) {
                saveBtn.disabled = true;
            }

            postJson(apiUrl, {
                content_type_id: ctId,
                object_id: objId,
                clarity: clarityVal || null,
                appropriateness: appropVal || null,
                measurability: measVal || null,
                note_text: noteText
            }).then(function (data) {
                if (!data || !data.ok) {
                    return;
                }
                var isNeg = !!data.has_negative;
                row.classList.toggle("is-flagged", isNeg);
                row.classList.toggle("is-evaluated", !isNeg);
                row.setAttribute("data-has-negative", isNeg ? "1" : "0");
                row.setAttribute("data-clarity", data.clarity || "");
                row.setAttribute("data-appropriateness", data.appropriateness || "");
                row.setAttribute("data-measurability", data.measurability || "");
                row.setAttribute("data-has-note", data.has_note_text ? "1" : "0");

                var setText = function (id, val) {
                    var el = document.getElementById(id);
                    if (el && typeof val === "number") {
                        el.textContent = String(val);
                    }
                };
                setText("aq-rev-total-eval", data.total_evaluated);
                setText("aq-rev-open-neg", data.open_negative_count);
                setText("aq-rev-resolved", data.resolved_count);
                setText("aq-flt-neg-cnt", data.open_negative_count);
                setText("aq-flt-unclear-cnt", data.unclear_count);
                setText("aq-flt-inapprop-cnt", data.inappropriate_count);
                setText("aq-flt-unreal-cnt", data.unrealistic_count);
                setText("aq-flt-note-cnt", data.with_note_count);

                if (!data.is_resolved) {
                    var resolvedPill = row.querySelector(".js-rev-resolved-pill");
                    if (resolvedPill) {
                        resolvedPill.remove();
                    }
                }

                var negChip = document.getElementById("aq-rev-neg-chip");
                if (negChip) {
                    negChip.classList.toggle("is-rose", data.open_negative_count > 0);
                    negChip.classList.toggle("is-emerald", data.open_negative_count === 0);
                }

                var approveBtn = document.getElementById("aq-btn-approve-to-qa");
                var gateBadge = document.getElementById("aq-rev-gate-badge");
                var gateHint = document.getElementById("aq-rev-gate-hint");
                if (approveBtn) {
                    approveBtn.disabled = !data.can_approve_review_to_qa;
                }
                if (gateBadge) {
                    gateBadge.className = "aq-badge " + (
                        data.can_approve_review_to_qa ? "aq-badge-success" : "aq-badge-danger"
                    );
                    gateBadge.textContent = data.can_approve_review_to_qa
                        ? "جاهز للإحالة لضابط الجودة ✓"
                        : ("توجد " + data.open_negative_count + " ملاحظات سلبية تمنع الإحالة");
                }
                if (gateHint) {
                    gateHint.style.display = data.can_approve_review_to_qa ? "none" : "";
                }

                applyFilters();
                showSaveToast("تم حفظ التقييم ✓", "success");
            }).catch(function (err) {
                showSaveToast((err && err.serverMessage) || "تعذر حفظ التقييم", "error");
            }).finally(function () {
                if (saveBtn) {
                    saveBtn.disabled = false;
                }
            });
        }

        document.addEventListener("change", function (e) {
            var sel = e.target.closest(".js-eval-clarity, .js-eval-appropriateness, .js-eval-measurability");
            if (!sel) {
                return;
            }
            var row = sel.closest("[data-eval-bar]");
            if (row) {
                saveEvalRow(row);
            }
        });

        document.addEventListener("click", function (e) {
            var btn = e.target.closest(".js-save-review-btn");
            if (!btn) {
                return;
            }
            var row = btn.closest("[data-eval-bar]");
            if (row) {
                saveEvalRow(row);
            }
        });

        document.addEventListener("keydown", function (e) {
            if (e.key !== "Enter") {
                return;
            }
            var inp = e.target.closest(".js-eval-note");
            if (!inp) {
                return;
            }
            e.preventDefault();
            var row = inp.closest("[data-eval-bar]");
            if (row) {
                saveEvalRow(row);
            }
        });
    }

    /* ----------------------------------------------------------------------
       11. تأكيد معالجة ملاحظات المراجع داخل معالج الموصّف (AJAX Resolve)
       ---------------------------------------------------------------------- */
    function initSpecifierNoteResolver() {
        document.addEventListener("click", function (e) {
            var btn = e.target.closest(".js-resolve-note-btn");
            if (!btn || btn.disabled) {
                return;
            }
            var apiUrl = btn.getAttribute("data-api-url");
            var noteId = parseInt(btn.getAttribute("data-note-id"), 10);
            var currentlyResolved = btn.getAttribute("data-resolved") === "1";
            if (!apiUrl || !noteId) {
                return;
            }
            var card = btn.closest("[data-spec-note-card]");
            var noteInput = card ? card.querySelector(".js-resolution-note-input") : null;
            var resolutionNote = noteInput ? noteInput.value.trim() : "";

            btn.disabled = true;
            postJson(apiUrl, {
                note_id: noteId,
                resolved: !currentlyResolved,
                resolution_note: resolutionNote
            })
                .then(function (data) {
                    if (!data || !data.ok) {
                        return;
                    }
                    var isRes = !!data.is_resolved;
                    btn.setAttribute("data-resolved", isRes ? "1" : "0");
                    btn.textContent = isRes ? "تمت المعالجة ✓ (تراجع)" : "تأكيد المعالجة ✓";
                    btn.classList.toggle("aq-btn-outline", isRes);
                    btn.classList.toggle("aq-btn-success", !isRes);

                    var card = btn.closest("[data-spec-note-card]");
                    if (card) {
                        var origNeg = card.getAttribute("data-has-negative") === "1";
                        card.classList.toggle("is-resolved", isRes);
                        card.classList.toggle("is-negative", !isRes && origNeg);
                        card.classList.toggle("is-info", !isRes && !origNeg);
                    }

                    var globalCnt = document.getElementById("aq-global-open-issues-count");
                    if (globalCnt) {
                        globalCnt.textContent = String(data.open_issues_count);
                    }
                    var banner = document.getElementById("aq-returned-notes-banner");
                    if (banner) {
                        var allResolved = data.open_issues_count === 0;
                        banner.classList.toggle("aq-alert-success", allResolved);
                        banner.classList.toggle("aq-alert-danger", !allResolved);
                        var openSub = banner.querySelector(".js-open-notes-subbanner");
                        var doneSub = banner.querySelector(".js-all-resolved-subbanner");
                        if (openSub) {
                            openSub.style.display = allResolved ? "none" : "";
                        }
                        if (doneSub) {
                            doneSub.style.display = allResolved ? "" : "none";
                        }
                    }
                    var submitBtn = document.getElementById("aq-btn-submit-to-reviewer");
                    if (submitBtn) {
                        submitBtn.disabled = !data.can_submit_to_reviewer;
                    }
                    showSaveToast(isRes ? "تم تأكيد معالجة الملاحظة ✓" : "أُعيد فتح الملاحظة", "success");
                })
                .catch(function (err) {
                    showSaveToast((err && err.serverMessage) || "تعذر تحديث حالة الملاحظة", "error");
                })
                .finally(function () {
                    btn.disabled = false;
                });
        });
    }

    function initAdminUnitParentSync() {
        var typeSel = document.getElementById("aq-add-unit-type");
        var parentSel = document.getElementById("aq-add-unit-parent");
        if (!typeSel || !parentSel) {
            return;
        }
        typeSel.addEventListener("change", function () {
            var targetType = "";
            if (typeSel.value === "department") {
                targetType = "faculty";
            } else if (typeSel.value === "faculty" || typeSel.value === "management") {
                targetType = "university";
            } else {
                parentSel.value = "";
                return;
            }
            var opts = Array.prototype.slice.call(parentSel.options);
            var match = opts.find(function (o) {
                return o.getAttribute("data-unit-type") === targetType;
            });
            if (match) {
                parentSel.value = match.value;
            }
        });
    }

    function boot() {
        initTooltips();
        initModalsAndMenus();
        initProjectMarksCalculator();
        initCurriculumMap();
        initInteractiveMatrices();
        initReferencePickers();
        initAnnex1RichEditor();
        initSynthesisWorkbench();
        initSpecLockUI();
        initReviewerWorkbench();
        initSpecifierNoteResolver();
        initAdminUnitParentSync();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
