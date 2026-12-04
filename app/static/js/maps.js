(function () {
    "use strict";

    const NOMINATIM_URL = "/api/maps/search";
    const DEFAULT_CENTER = [12.9716, 77.5946];
    const mapInstances = new WeakMap();
    const initializedMaps = new WeakSet();

    function tileLayer() {
        return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
            maxZoom: 19,
        });
    }

    function initializeMap(mapEl, zoom) {
        if (!mapEl || typeof L === "undefined") return null;
        if (mapInstances.has(mapEl)) return mapInstances.get(mapEl);
        const initialization = initializeMapOnce(mapEl, zoom).catch(function (error) {
            mapInstances.delete(mapEl);
            throw error;
        });
        mapInstances.set(mapEl, initialization);
        return initialization;
    }

    async function initializeMapOnce(mapEl, zoom) {
        mapEl.style.width = "100%";
        mapEl.style.height = "450px";

        for (let attempt = 0; attempt < 60; attempt += 1) {
            if (mapEl.clientWidth > 0 && mapEl.clientHeight > 0) break;
            await new Promise(function (resolve) {
                window.requestAnimationFrame(resolve);
            });
        }
        if (mapEl.clientWidth <= 0 || mapEl.clientHeight <= 0) {
            throw new Error("The map container has no visible size. Refresh the page and try again.");
        }

        const map = L.map(mapEl, {
            center: DEFAULT_CENTER,
            zoom: zoom || 12,
            zoomControl: true,
            attributionControl: true,
        });
        mapInstances.set(mapEl, map);

        const tiles = tileLayer().addTo(map);
        tiles.on("tileerror", function () {
            showMapError("Some OpenStreetMap tiles could not be loaded. Check your connection or retry shortly.");
        });

        const loadingMessage = mapEl.querySelector(".map-loading-message");
        if (loadingMessage) loadingMessage.remove();

        window.requestAnimationFrame(function () {
            map.invalidateSize(true);
        });
        window.setTimeout(function () { map.invalidateSize(true); }, 250);

        let resizeTimer = null;
        window.addEventListener("resize", function () {
            window.clearTimeout(resizeTimer);
            resizeTimer = window.setTimeout(function () {
                map.invalidateSize(true);
            }, 150);
        });
        if ("ResizeObserver" in window) {
            const resizeObserver = new ResizeObserver(function () {
                map.invalidateSize(true);
            });
            resizeObserver.observe(mapEl);
        }
        return map;
    }

    function showMapError(message) {
        const banner = document.getElementById("maps-error-banner");
        if (!banner) return;
        banner.textContent = message;
        banner.classList.remove("d-none");
    }

    function clearMapError() {
        const banner = document.getElementById("maps-error-banner");
        if (banner) banner.classList.add("d-none");
    }

    async function searchNominatim(query, signal) {
        const response = await fetch(`${NOMINATIM_URL}?q=${encodeURIComponent(query)}`, {
            headers: { "Accept": "application/json" },
            signal: signal,
        });
        if (!response.ok) throw new Error("Location search is temporarily unavailable.");
        return response.json();
    }

    function bindLocationSearch(inputEl, latEl, lngEl, placeIdEl, onSelect, onInput) {
        if (!inputEl) return;

        let list = document.getElementById(`${inputEl.id}-suggestions`);
        if (!list) {
            list = document.createElement("div");
            list.id = `${inputEl.id}-suggestions`;
            list.className = "list-group position-absolute w-100 shadow-sm";
            list.style.zIndex = "1050";
            inputEl.parentElement.classList.add("position-relative");
            inputEl.parentElement.appendChild(list);
        }

        let debounceTimer = null;
        let activeRequest = null;
        let requestSequence = 0;
        inputEl.addEventListener("input", function () {
            const query = inputEl.value.trim();
            if (latEl) latEl.value = "";
            if (lngEl) lngEl.value = "";
            if (placeIdEl) placeIdEl.value = "";
            list.innerHTML = "";
            if (activeRequest) activeRequest.abort();
            clearTimeout(debounceTimer);
            if (typeof onInput === "function") onInput();
            if (query.length < 3) return;

            debounceTimer = setTimeout(async function () {
                const currentRequest = ++requestSequence;
                activeRequest = new AbortController();
                try {
                    const results = await searchNominatim(query, activeRequest.signal);
                    if (currentRequest !== requestSequence) return;
                    list.innerHTML = "";
                    if (!results.length) {
                        const empty = document.createElement("div");
                        empty.className = "list-group-item small text-muted";
                        empty.textContent = "No matching locations found.";
                        list.appendChild(empty);
                        return;
                    }
                    results.forEach(function (result) {
                        const button = document.createElement("button");
                        button.type = "button";
                        button.className = "list-group-item list-group-item-action small";
                        button.textContent = result.display_name;
                        button.addEventListener("click", function () {
                            inputEl.value = result.display_name;
                            if (latEl) latEl.value = Number(result.lat).toFixed(6);
                            if (lngEl) lngEl.value = Number(result.lon).toFixed(6);
                            if (placeIdEl) placeIdEl.value = `osm-${result.osm_type}-${result.osm_id}`;
                            list.innerHTML = "";
                            if (typeof onSelect === "function") {
                                onSelect({
                                    lat: Number(result.lat),
                                    lng: Number(result.lon),
                                    name: result.display_name,
                                    placeId: `osm-${result.osm_type}-${result.osm_id}`,
                                });
                            }
                        });
                        list.appendChild(button);
                    });
                } catch (error) {
                    if (error.name !== "AbortError") showMapError(error.message);
                }
            }, 1000);
        });
    }

    async function calculateOsrmRoute(srcLat, srcLng, dstLat, dstLng) {
        const params = new URLSearchParams({
            source_lat: srcLat,
            source_lng: srcLng,
            dest_lat: dstLat,
            dest_lng: dstLng,
        });
        const response = await fetch(`/api/maps/route?${params.toString()}`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "OSRM route service returned an error.");
        return data;
    }

    function createMap(mapEl, zoom) {
        return initializeMap(mapEl, zoom || 12);
    }

    window.initCreateRideMap = async function () {
        const mapEl = document.getElementById("create-ride-map");
        if (!mapEl || initializedMaps.has(mapEl)) return;
        if (typeof L === "undefined") {
            const loadingMessage = mapEl.querySelector(".map-loading-message");
            if (loadingMessage) loadingMessage.remove();
            showMapError("The map library could not be loaded. Refresh the page or check your connection.");
            return;
        }

        let map;
        try {
            map = await createMap(mapEl, 12);
        } catch (error) {
            showMapError(error.message);
            return;
        }
        if (!map) return;
        initializedMaps.add(mapEl);

        const sourceName = document.getElementById("source_name");
        const destinationName = document.getElementById("destination_name");
        const srcLat = document.getElementById("source_lat");
        const srcLng = document.getElementById("source_lng");
        const dstLat = document.getElementById("destination_lat");
        const dstLng = document.getElementById("destination_lng");
        const distanceInput = document.getElementById("distance_km");
        const durationInput = document.getElementById("duration_minutes");
        const polylineInput = document.getElementById("encoded_polyline");
        const routeSummary = document.getElementById("route-summary");

        let sourceMarker = null;
        let destinationMarker = null;
        let routeLine = null;
        let routeRequestSequence = 0;
        let activeLocation = "source";

        function markerIcon(kind) {
            const isPickup = kind === "source";
            return L.divIcon({
                className: `ride-location-marker ${isPickup ? "ride-location-marker-pickup" : "ride-location-marker-dropoff"}`,
                html: `<span><b>${isPickup ? "P" : "D"}</b></span>`,
                iconSize: [32, 38],
                iconAnchor: [16, 34],
                popupAnchor: [0, -32],
            });
        }

        function clearRoute() {
            routeRequestSequence += 1;
            if (routeLine) {
                map.removeLayer(routeLine);
                routeLine = null;
            }
            distanceInput.value = "";
            durationInput.value = "";
            polylineInput.value = "";
            routeSummary.classList.add("d-none");
        }

        async function refreshRoute() {
            const sLat = parseFloat(srcLat.value);
            const sLng = parseFloat(srcLng.value);
            const dLat = parseFloat(dstLat.value);
            const dLng = parseFloat(dstLng.value);
            if (![sLat, sLng, dLat, dLng].every(Number.isFinite)) return;

            clearMapError();
            const currentRequest = ++routeRequestSequence;
            try {
                const route = await calculateOsrmRoute(sLat, sLng, dLat, dLng);
                if (currentRequest !== routeRequestSequence) return;

                routeLine = L.geoJSON(route.geometry, {
                    style: { color: "#198754", weight: 5, opacity: 0.85 },
                }).addTo(map);
                const distanceKm = Number(route.distance_km).toFixed(2);
                distanceInput.value = distanceKm;
                durationInput.value = route.duration_minutes;
                polylineInput.value = JSON.stringify(route.geometry);
                routeSummary.classList.remove("d-none");
                routeSummary.innerHTML = `<strong>Route calculated:</strong> ${distanceKm} km &bull; Estimated duration: ${route.duration_minutes} minutes`;

                // Include both endpoint markers when framing the complete road route.
                const routeBounds = routeLine.getBounds();
                routeBounds.extend(sourceMarker.getLatLng());
                routeBounds.extend(destinationMarker.getLatLng());
                map.fitBounds(routeBounds, { padding: [40, 40], maxZoom: 16 });
            } catch (error) {
                if (currentRequest === routeRequestSequence) showMapError(error.message);
            }
        }

        function setLocation(kind, lat, lng, name, placeId, shouldFly) {
            const isSource = kind === "source";
            const nameInput = isSource ? sourceName : destinationName;
            const latInput = isSource ? srcLat : dstLat;
            const lngInput = isSource ? srcLng : dstLng;
            const placeInput = document.getElementById(isSource ? "source_place_id" : "destination_place_id");
            let marker = isSource ? sourceMarker : destinationMarker;

            latInput.value = Number(lat).toFixed(6);
            lngInput.value = Number(lng).toFixed(6);
            nameInput.value = name || nameInput.value || `Map location (${Number(lat).toFixed(5)}, ${Number(lng).toFixed(5)})`;
            placeInput.value = placeId || "";

            if (!marker) {
                marker = L.marker([lat, lng], {
                    draggable: true,
                    icon: markerIcon(kind),
                }).addTo(map).bindPopup(isSource ? "Pickup" : "Drop-off");
                marker.on("dragend", function (event) {
                    const position = event.target.getLatLng();
                    setLocation(kind, position.lat, position.lng, null, "", false);
                });
                if (isSource) sourceMarker = marker;
                else destinationMarker = marker;
            } else {
                marker.setLatLng([lat, lng]);
            }

            clearRoute();
            if (shouldFly) map.flyTo([lat, lng], 16, { duration: 0.8 });
            refreshRoute();
        }

        function clearLocation(kind) {
            const isSource = kind === "source";
            const marker = isSource ? sourceMarker : destinationMarker;
            if (marker) map.removeLayer(marker);
            if (isSource) sourceMarker = null;
            else destinationMarker = null;
            clearRoute();
        }

        function setActiveLocation(kind) {
            activeLocation = kind;
            const pickupButton = document.getElementById("select-pickup-map");
            const destinationButton = document.getElementById("select-destination-map");
            pickupButton.classList.toggle("active", kind === "source");
            pickupButton.classList.toggle("btn-success", kind === "source");
            pickupButton.classList.toggle("btn-outline-success", kind !== "source");
            destinationButton.classList.toggle("active", kind === "destination");
            destinationButton.classList.toggle("btn-danger", kind === "destination");
            destinationButton.classList.toggle("btn-outline-danger", kind !== "destination");
        }

        bindLocationSearch(sourceName, srcLat, srcLng,
            document.getElementById("source_place_id"),
            function (location) {
                setActiveLocation("source");
                setLocation("source", location.lat, location.lng, location.name, location.placeId, true);
            },
            function () { clearLocation("source"); });
        bindLocationSearch(destinationName, dstLat, dstLng,
            document.getElementById("destination_place_id"),
            function (location) {
                setActiveLocation("destination");
                setLocation("destination", location.lat, location.lng, location.name, location.placeId, true);
            },
            function () { clearLocation("destination"); });

        document.getElementById("select-pickup-map").addEventListener("click", function () {
            setActiveLocation("source");
        });
        document.getElementById("select-destination-map").addEventListener("click", function () {
            setActiveLocation("destination");
        });
        sourceName.addEventListener("focus", function () { setActiveLocation("source"); });
        destinationName.addEventListener("focus", function () { setActiveLocation("destination"); });

        map.on("click", async function (event) {
            const kind = activeLocation;
            const nameInput = kind === "source" ? sourceName : destinationName;
            const lat = event.latlng.lat;
            const lng = event.latlng.lng;
            const mapLabel = `Map location (${lat.toFixed(5)}, ${lng.toFixed(5)})`;
            setLocation(kind, lat, lng, mapLabel, "", true);
            try {
                const response = await fetch(
                    `/api/maps/reverse?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}`
                );
                if (!response.ok) return;
                const location = await response.json();
                if (location.display_name) nameInput.value = location.display_name;
            } catch (_error) {
                showMapError("Location name lookup is unavailable. The selected coordinates are still set.");
            }
        });

    };

    window.initSearchAutocomplete = async function () {
        const mapEl = document.getElementById("search-map");
        if (mapEl && initializedMaps.has(mapEl)) return;
        bindLocationSearch(
            document.getElementById("search-source"),
            document.getElementById("search-source-lat"),
            document.getElementById("search-source-lng"),
            null
        );
        bindLocationSearch(
            document.getElementById("search-dest"),
            document.getElementById("search-dest-lat"),
            document.getElementById("search-dest-lng"),
            null
        );

        if (mapEl && typeof L !== "undefined") {
            let map;
            try {
                map = await createMap(mapEl);
            } catch (error) {
                showMapError(error.message);
                return;
            }
            if (!map) return;
            initializedMaps.add(mapEl);
            const markers = [];
            document.querySelectorAll(".ride-map-data").forEach(function (card) {
                const marker = L.marker([Number(card.dataset.sourceLat), Number(card.dataset.sourceLng)])
                    .addTo(map)
                    .bindPopup(card.dataset.sourceName);
                markers.push(marker);
                L.marker([Number(card.dataset.destinationLat), Number(card.dataset.destinationLng)])
                    .addTo(map)
                    .bindPopup(card.dataset.destinationName);
            });
            if (markers.length) {
                const group = L.featureGroup(markers);
                map.fitBounds(group.getBounds(), { padding: [25, 25], maxZoom: 12 });
            }
        }
    };

    window.initRideDetailMap = async function () {
        const mapEl = document.getElementById("ride-detail-map");
        if (!mapEl || typeof L === "undefined") return;
        if (initializedMaps.has(mapEl)) return;
        const sLat = parseFloat(mapEl.dataset.srcLat);
        const sLng = parseFloat(mapEl.dataset.srcLng);
        const dLat = parseFloat(mapEl.dataset.dstLat);
        const dLng = parseFloat(mapEl.dataset.dstLng);
        let map;
        try {
            map = await createMap(mapEl);
        } catch (error) {
            showMapError(error.message);
            return;
        }
        if (!map) return;
        initializedMaps.add(mapEl);
        map.setView([sLat, sLng], 10);
        L.marker([sLat, sLng]).addTo(map).bindPopup("Pickup");
        L.marker([dLat, dLng]).addTo(map).bindPopup("Drop-off");

        calculateOsrmRoute(sLat, sLng, dLat, dLng)
            .then(function (route) {
                const line = L.geoJSON(route.geometry, {
                    style: { color: "#198754", weight: 5, opacity: 0.85 },
                }).addTo(map);
                map.fitBounds(line.getBounds(), { padding: [25, 25] });
            })
            .catch(function (error) {
                map.fitBounds([[sLat, sLng], [dLat, dLng]], { padding: [25, 25] });
                showMapError(error.message);
            });
    };
})();
