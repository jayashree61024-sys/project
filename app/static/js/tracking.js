(function () {
    "use strict";

    let map = null;
    let driverMarker = null;
    let watchId = null;
    let pollTimer = null;
    let mapInitialized = false;

    function showAlert(msg, type) {
        const el = document.getElementById("tracking-alert");
        if (!el) return;
        el.className = `alert alert-${type || "warning"}`;
        el.textContent = msg;
        el.classList.remove("d-none");
    }

    function clearAlert() {
        const el = document.getElementById("tracking-alert");
        if (el) el.classList.add("d-none");
    }

    function updateTelemetryUI(data) {
        const rideBadge = document.getElementById("ride-status-badge");
        const sharingBadge = document.getElementById("sharing-status-badge");
        const timeEl = document.getElementById("latest-time");
        const statusEl = document.getElementById("tracking-status-message");

        if (rideBadge && data.ride_status) rideBadge.textContent = data.ride_status;
        if (sharingBadge) {
            sharingBadge.textContent = data.is_tracking_enabled ? "Active" : "Inactive";
            sharingBadge.className = `badge ${data.is_tracking_enabled ? "bg-success" : "bg-secondary"}`;
        }

        if (statusEl) {
            if (data.ride_status === "completed") {
                statusEl.textContent = "Ride completed. Live tracking has ended.";
            } else if (data.ride_status === "cancelled") {
                statusEl.textContent = "Ride cancelled. Live tracking has ended.";
            } else if (data.location) {
                statusEl.textContent = "Live driver location is available.";
            } else if (data.is_tracking_enabled) {
                statusEl.textContent = "Waiting for driver's GPS location.";
            } else if (data.tracking_has_been_enabled) {
                statusEl.textContent = "Driver has stopped sharing location.";
            } else {
                statusEl.textContent = "Driver has not started tracking.";
            }
        }

        if (data.location) {
            const lat = Number(data.location.latitude);
            const lng = Number(data.location.longitude);
            if (timeEl) timeEl.textContent = data.location.display_time || data.location.recorded_at;

            if (map && typeof L !== "undefined") {
                if (!driverMarker) {
                    driverMarker = L.marker([lat, lng], {
                        icon: L.divIcon({
                            className: "driver-car-marker",
                            html: '<span class="bi bi-car-front-fill" role="img" aria-label="Driver vehicle"></span>',
                            iconSize: [42, 42],
                            iconAnchor: [21, 21],
                        }),
                    }).addTo(map).bindPopup("Driver live location");
                } else {
                    driverMarker.setLatLng([lat, lng]);
                }
                map.panTo([lat, lng]);
            }
        } else {
            if (timeEl) timeEl.textContent = "—";
            if (driverMarker && map) {
                map.removeLayer(driverMarker);
                driverMarker = null;
            }
        }
    }

    window.initLiveTrackingMap = function () {
        const mapEl = document.getElementById("live-tracking-map");
        if (!mapEl || typeof L === "undefined" || mapInitialized) return;
        mapInitialized = true;

        const sLat = parseFloat(mapEl.dataset.srcLat);
        const sLng = parseFloat(mapEl.dataset.srcLng);
        const dLat = parseFloat(mapEl.dataset.dstLat);
        const dLng = parseFloat(mapEl.dataset.dstLng);
        map = L.map(mapEl).setView([sLat, sLng], 11);
        const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
            maxZoom: 19,
        }).addTo(map);
        tiles.on("tileerror", function () {
            showAlert("Some OpenStreetMap tiles could not be loaded. Check your connection and try again.", "warning");
        });
        L.marker([sLat, sLng]).addTo(map).bindPopup("Pickup");
        L.marker([dLat, dLng]).addTo(map).bindPopup("Drop-off");
        map.fitBounds([[sLat, sLng], [dLat, dLng]], { padding: [25, 25] });
        requestAnimationFrame(function () { map.invalidateSize({ pan: false }); });
        window.addEventListener("resize", function () { map.invalidateSize({ pan: false }); });
        const loadingMessage = mapEl.querySelector(".map-loading-message");
        if (loadingMessage) loadingMessage.remove();

        const routeParams = new URLSearchParams({
            source_lat: sLat,
            source_lng: sLng,
            dest_lat: dLat,
            dest_lng: dLng,
        });
        fetch(`/api/maps/route?${routeParams.toString()}`)
            .then(async function (response) {
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || "Route preview is unavailable.");
                return data;
            })
            .then(function (route) {
                if (route.geometry) {
                    const line = L.geoJSON(route.geometry, {
                        style: { color: "#198754", weight: 5, opacity: 0.85 },
                    }).addTo(map);
                    map.fitBounds(line.getBounds(), { padding: [25, 25] });
                }
            })
            .catch(function (error) {
                showAlert(`${error.message} Live GPS updates may still continue.`, "warning");
            });
    };

    document.addEventListener("DOMContentLoaded", function () {
        const mapEl = document.getElementById("live-tracking-map");
        if (!mapEl) return;

        if (typeof L !== "undefined") window.initLiveTrackingMap();
        const rideId = mapEl.dataset.rideId;
        const isDriver = mapEl.dataset.isDriver === "true";

        async function pollLocation() {
            try {
                const res = await fetch(`/api/tracking/${rideId}/location`);
                if (!res.ok) {
                    const data = await res.json().catch(() => ({}));
                    throw new Error(data.error || "Unable to refresh live tracking.");
                }
                const data = await res.json();
                updateTelemetryUI(data);
                if (data.ride_status === "completed" || data.ride_status === "cancelled") {
                    stopBrowserGeolocation();
                }
            } catch (error) {
                showAlert(error.message, "warning");
            }
        }

        function stopBrowserGeolocation() {
            if (watchId !== null && navigator.geolocation) {
                navigator.geolocation.clearWatch(watchId);
                watchId = null;
            }
        }

        function startBrowserGeolocation() {
            if (!navigator.geolocation) {
                showAlert("Geolocation is not supported by this browser.", "danger");
                return;
            }
            if (!window.isSecureContext &&
                location.hostname !== "localhost" &&
                location.hostname !== "127.0.0.1") {
                showAlert("Live GPS requires HTTPS when the app is deployed outside localhost.", "danger");
                return;
            }
            stopBrowserGeolocation();
            let lastSentAt = 0;

            watchId = navigator.geolocation.watchPosition(
                async function (position) {
                    const now = Date.now();
                    if (now - lastSentAt < 10000) return;
                    lastSentAt = now;
                    clearAlert();
                    try {
                        const data = await window.RideLink.fetchJson(`/api/tracking/${rideId}/location`, {
                            method: "POST",
                            body: JSON.stringify({
                                latitude: position.coords.latitude,
                                longitude: position.coords.longitude,
                                accuracy: position.coords.accuracy,
                                heading: position.coords.heading,
                                speed: position.coords.speed,
                            }),
                        });
                        updateTelemetryUI({
                            ride_status: "active",
                            is_tracking_enabled: true,
                            location: data.location,
                        });
                    } catch (err) {
                        showAlert(err.message, "warning");
                    }
                },
                function (geoError) {
                    if (geoError.code === geoError.PERMISSION_DENIED) {
                        showAlert("Location permission was denied. Enable GPS permission in your browser to share your location.", "danger");
                    } else if (geoError.code === geoError.POSITION_UNAVAILABLE) {
                        showAlert("GPS position is currently unavailable.", "warning");
                    } else if (geoError.code === geoError.TIMEOUT) {
                        showAlert("Timed out waiting for GPS signal. Retrying...", "warning");
                    } else {
                        showAlert("Unable to read device location.", "warning");
                    }
                },
                { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 }
            );
        }

        if (isDriver) {
            const consentBox = document.getElementById("tracking-consent-checkbox");
            const startBtn = document.getElementById("start-sharing-btn");
            const stopBtn = document.getElementById("stop-sharing-btn");

            if (startBtn) {
                startBtn.addEventListener("click", async function () {
                    clearAlert();
                    if (!consentBox || !consentBox.checked) {
                        showAlert("Please check the consent box before starting live sharing.", "warning");
                        return;
                    }
                    try {
                        const state = await window.RideLink.fetchJson(`/api/tracking/${rideId}/consent`, {
                            method: "POST",
                            body: JSON.stringify({ enable: true }),
                        });
                        updateTelemetryUI(state);
                        startBrowserGeolocation();
                    } catch (err) {
                        showAlert(err.message, "danger");
                    }
                });
            }

            if (stopBtn) {
                stopBtn.addEventListener("click", async function () {
                    clearAlert();
                    stopBrowserGeolocation();
                    try {
                        const state = await window.RideLink.fetchJson(`/api/tracking/${rideId}/consent`, {
                            method: "POST",
                            body: JSON.stringify({ enable: false }),
                        });
                        updateTelemetryUI(state);
                    } catch (err) {
                        showAlert(err.message, "danger");
                    }
                });
            }

            if (mapEl.dataset.rideStatus === "active" && mapEl.dataset.trackingEnabled === "true") {
                startBrowserGeolocation();
            }
        }

        pollLocation();
        pollTimer = setInterval(pollLocation, 5000);
        window.addEventListener("beforeunload", function () {
            if (pollTimer) clearInterval(pollTimer);
            stopBrowserGeolocation();
        });
    });
})();
