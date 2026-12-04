(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        const historyEl = document.getElementById("chat-history");
        const formEl = document.getElementById("chat-form");
        const inputEl = document.getElementById("chat-input");
        const errorEl = document.getElementById("chat-error");
        const reportForm = document.getElementById("report-form");
        if (!historyEl || !formEl) return;

        const bookingId = historyEl.dataset.bookingId;
        const currentUserId = parseInt(historyEl.dataset.currentUserId, 10);
        let lastMessageId = parseInt(historyEl.dataset.lastMessageId || "0", 10);

        function scrollToBottom() {
            historyEl.scrollTop = historyEl.scrollHeight;
        }
        scrollToBottom();

        function showError(msg) {
            if (!errorEl) return;
            errorEl.textContent = msg;
            errorEl.classList.remove("d-none");
        }

        function hideError() {
            if (errorEl) errorEl.classList.add("d-none");
        }

        function renderMessage(msg) {
            if (historyEl.querySelector(`[data-message-id="${msg.id}"]`)) return;

            const emptyPlaceholder = document.getElementById("empty-chat-placeholder");
            if (emptyPlaceholder) emptyPlaceholder.remove();

            const isMine = msg.sender_id === currentUserId;
            const wrapper = document.createElement("div");
            wrapper.className = `d-flex flex-column ${isMine ? "align-items-end" : "align-items-start"}`;
            wrapper.dataset.messageId = msg.id;

            let reportHtml = "";
            if (!isMine) {
                if (msg.is_reported) {
                    reportHtml = `<span class="badge bg-danger-subtle text-danger">Reported</span>`;
                } else {
                    reportHtml = `<button type="button" class="btn btn-link btn-sm p-0 text-danger text-decoration-none report-msg-btn" data-message-id="${msg.id}" data-bs-toggle="modal" data-bs-target="#reportModal"><i class="bi bi-flag"></i> Report</button>`;
                }
            }

            wrapper.innerHTML = `
                <div class="chat-bubble ${isMine ? "chat-bubble-mine" : "chat-bubble-theirs"}">
                    <div class="small fw-semibold mb-1">
                        <span>${window.RideLink.escapeHtml(msg.sender_name)} (${window.RideLink.escapeHtml(msg.sender_role)})</span>
                    </div>
                    <div>${window.RideLink.escapeHtml(msg.content)}</div>
                    <div class="d-flex justify-content-between align-items-center gap-3 mt-1" style="font-size: 0.72rem; opacity: 0.85;">
                        <span>${window.RideLink.escapeHtml(msg.display_time)}</span>
                        ${reportHtml}
                    </div>
                </div>
            `;
            historyEl.appendChild(wrapper);
            lastMessageId = Math.max(lastMessageId, msg.id);
            scrollToBottom();
        }

        formEl.addEventListener("submit", async function (e) {
            e.preventDefault();
            hideError();
            const content = inputEl.value.trim();
            if (!content) return;

            try {
                const data = await window.RideLink.fetchJson(`/api/chat/${bookingId}/messages`, {
                    method: "POST",
                    body: JSON.stringify({ content: content }),
                });
                renderMessage(data.message);
                inputEl.value = "";
            } catch (err) {
                showError(err.message);
            }
        });

        // Delegate report button clicks
        historyEl.addEventListener("click", function (e) {
            const btn = e.target.closest(".report-msg-btn");
            if (!btn) return;
            document.getElementById("report-message-id").value = btn.dataset.messageId;
        });

        if (reportForm) {
            reportForm.addEventListener("submit", async function (e) {
                e.preventDefault();
                const msgId = document.getElementById("report-message-id").value;
                const reasonBase = document.getElementById("report-reason").value;
                const details = document.getElementById("report-details").value.trim();
                const fullReason = details ? `${reasonBase}: ${details}` : reasonBase;

                try {
                    await window.RideLink.fetchJson(`/api/messages/${msgId}/report`, {
                        method: "POST",
                        body: JSON.stringify({ reason: fullReason }),
                    });
                    const btn = historyEl.querySelector(`.report-msg-btn[data-message-id="${msgId}"]`);
                    if (btn) {
                        btn.outerHTML = `<span class="badge bg-danger-subtle text-danger">Reported</span>`;
                    }
                    const modalEl = document.getElementById("reportModal");
                    const modal = bootstrap.Modal.getInstance(modalEl);
                    if (modal) modal.hide();
                    reportForm.reset();
                } catch (err) {
                    showError(err.message);
                }
            });
        }

        // Poll for new messages every 4 seconds
        setInterval(async function () {
            try {
                const res = await fetch(`/api/chat/${bookingId}/messages?after_id=${lastMessageId}`);
                if (!res.ok) return;
                const data = await res.json();
                (data.messages || []).forEach(renderMessage);
            } catch (_err) {
                // Ignore transient polling failures
            }
        }, 4000);
    });
})();
