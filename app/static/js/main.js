(function () {
    "use strict";

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute("content") : "";
    }

    window.RideLink = {
        getCsrfToken: getCsrfToken,

        async fetchJson(url, options) {
            const opts = Object.assign({ headers: {} }, options || {});
            opts.headers = Object.assign(
                {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                },
                opts.headers
            );
            const response = await fetch(url, opts);
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || `Request failed (${response.status})`);
            }
            return data;
        },

        escapeHtml(str) {
            const div = document.createElement("div");
            div.textContent = str == null ? "" : String(str);
            return div.innerHTML;
        },
    };

    // Lightweight unread badge updater for authenticated users
    function pollUnreadBadges() {
        const msgBadge = document.getElementById("nav-unread-messages");
        const notifBadge = document.getElementById("nav-unread-notifications");
        if (!msgBadge && !notifBadge) return;

        fetch("/api/unread-counts")
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (!data) return;
                if (msgBadge) {
                    msgBadge.textContent = data.unread_messages;
                    msgBadge.classList.toggle("d-none", data.unread_messages <= 0);
                }
                if (notifBadge) {
                    notifBadge.textContent = data.unread_notifications;
                    notifBadge.classList.toggle("d-none", data.unread_notifications <= 0);
                }
            })
            .catch(() => {});
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll("[data-password-toggle]").forEach((button) => {
            button.addEventListener("click", function () {
                const input = document.getElementById(button.dataset.passwordToggle);
                if (!input) return;
                const show = input.type === "password";
                input.type = show ? "text" : "password";
                button.textContent = show ? "Hide" : "Show";
                button.setAttribute("aria-label", `${show ? "Hide" : "Show"} password`);
            });
        });
        if (document.body.dataset.authenticated === "true") {
            setInterval(pollUnreadBadges, 15000);
        }
    });
})();
