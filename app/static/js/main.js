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
        const cancellationModalElement = document.getElementById("bookingCancellationModal");
        const cancellationForm = document.getElementById("booking-cancellation-form");
        if (cancellationModalElement && cancellationForm) {
            const cancellationModal = bootstrap.Modal.getOrCreateInstance(cancellationModalElement);
            const cancellationError = document.getElementById("booking-cancellation-error");
            const cancellationAlert = document.getElementById("booking-cancellation-alert");
            const cancellationSubmit = document.getElementById("booking-cancellation-submit");

            document.addEventListener("click", function (event) {
                const trigger = event.target.closest("[data-cancel-booking]");
                if (!trigger) return;
                cancellationForm.action = trigger.dataset.cancelUrl;
                cancellationForm.reset();
                cancellationError.classList.add("d-none");
                cancellationError.textContent = "";
                cancellationSubmit.disabled = false;
                cancellationModal.show();
            });

            cancellationForm.addEventListener("submit", async function (event) {
                event.preventDefault();
                cancellationError.classList.add("d-none");
                cancellationSubmit.disabled = true;
                try {
                    const response = await fetch(cancellationForm.action, {
                        method: "POST",
                        body: new FormData(cancellationForm),
                        headers: {
                            Accept: "application/json",
                            "X-CSRFToken": window.RideLink.getCsrfToken(),
                        },
                    });
                    const data = await response.json();
                    if (!response.ok) throw new Error(data.error || "Unable to cancel this booking.");

                    const bookingId = cancellationForm.action.match(/\/bookings\/(\d+)\/cancel/);
                    const bookingCard = bookingId && document.getElementById(`booking-${bookingId[1]}`);
                    if (bookingCard) {
                        const status = bookingCard.querySelector(".booking-status");
                        if (status) {
                            status.textContent = "Cancelled";
                            status.className = "booking-status badge bg-danger";
                        }
                        bookingCard.querySelectorAll("[data-cancel-booking]").forEach((button) => button.remove());
                    }

                    cancellationModal.hide();
                    cancellationAlert.replaceChildren();
                    const alert = document.createElement("div");
                    alert.className = "alert alert-success alert-dismissible fade show";
                    alert.setAttribute("role", "status");
                    alert.append(document.createTextNode(data.message));
                    if (data.alternative_url) {
                        const link = document.createElement("a");
                        link.href = data.alternative_url;
                        link.className = "alert-link ms-2";
                        link.textContent = "Review alternative rides";
                        alert.append(link);
                    }
                    const close = document.createElement("button");
                    close.type = "button";
                    close.className = "btn-close";
                    close.dataset.bsDismiss = "alert";
                    close.setAttribute("aria-label", "Close");
                    alert.append(close);
                    cancellationAlert.append(alert);
                    cancellationAlert.classList.remove("d-none");
                } catch (error) {
                    cancellationError.textContent = error.message;
                    cancellationError.classList.remove("d-none");
                } finally {
                    cancellationSubmit.disabled = false;
                }
            });
        }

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
