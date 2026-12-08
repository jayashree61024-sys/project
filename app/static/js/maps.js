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

    function locationMarkerIcon(kind) {
        const isPickup = kind === "source";
        return L.divIcon({
            className: `ride-location-marker ${isPickup ? "ride-location-marker-pickup" : "ride-location-marker-dropoff"}`,
            html: `<span><b>${isPickup ? "P" : "D"}</b></span>`,
            iconSize: [32, 38],
            iconAnchor: [16, 34],
            popupAnchor: [0, -32],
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
                    icon: locationMarkerIcon(kind),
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
        if (!mapEl || initializedMaps.has(mapEl)) return;
        const formEl = document.getElementById("ride-search-form");
        const sourceName = document.getElementById("search-source");
        const destinationName = document.getElementById("search-dest");
        const routeSummary = document.getElementById("search-route-summary");
        const sourceLat = document.getElementById("search-source-lat");
        const sourceLng = document.getElementById("search-source-lng");
        const destLat = document.getElementById("search-dest-lat");
        const destLng = document.getElementById("search-dest-lng");
        const routeSummaryText = document.getElementById("search-route-summary-text");
        const routeSpinner = document.getElementById("search-route-spinner");
        let map = null;
        let sourceMarker = null;
        let destinationMarker = null;
        let routeLine = null;
        let routeBounds = null;
        let routeRequestSequence = 0;
        let activeLocation = "source";
        const locationRevision = { source: 0, destination: 0 };

        function setRouteSummary(message, isError, isLoading) {
            if (!routeSummary) return;
            if (routeSummaryText) routeSummaryText.textContent = message;
            else routeSummary.textContent = message;
            routeSummary.classList.toggle("alert-danger", Boolean(isError));
            routeSummary.classList.toggle("alert-light", !isError);
            routeSummary.setAttribute("aria-busy", String(Boolean(isLoading)));
            if (routeSpinner) routeSpinner.classList.toggle("d-none", !isLoading);
        }

        function readCoordinates() {
            return [
                Number.parseFloat(sourceLat.value),
                Number.parseFloat(sourceLng.value),
                Number.parseFloat(destLat.value),
                Number.parseFloat(destLng.value),
            ];
        }

        function validCoordinatePair(latitude, longitude) {
            return Number.isFinite(latitude) && Number.isFinite(longitude)
                && latitude >= -90 && latitude <= 90
                && longitude >= -180 && longitude <= 180;
        }

        function validSearchCoordinates(coordinates) {
            return validCoordinatePair(coordinates[0], coordinates[1])
                && validCoordinatePair(coordinates[2], coordinates[3]);
        }

        function removeRouteLine() {
            if (routeLine && map) map.removeLayer(routeLine);
            routeLine = null;
            routeBounds = null;
        }

        function setActiveLocation(kind) {
            activeLocation = kind;
            const pickupButton = document.getElementById("search-select-pickup-map");
            const destinationButton = document.getElementById("search-select-destination-map");
            pickupButton.classList.toggle("active", kind === "source");
            pickupButton.classList.toggle("btn-success", kind === "source");
            pickupButton.classList.toggle("btn-outline-success", kind !== "source");
            destinationButton.classList.toggle("active", kind === "destination");
            destinationButton.classList.toggle("btn-danger", kind === "destination");
            destinationButton.classList.toggle("btn-outline-danger", kind !== "destination");
        }

        async function updateRoutePreview() {
            const requestSequence = ++routeRequestSequence;
            removeRouteLine();
            const coordinates = readCoordinates();
            if (!validSearchCoordinates(coordinates)) {
                setRouteSummary(
                    "Select pickup and drop-off locations to preview the road route and find rides travelling in the same direction.",
                    false
                );
                return;
            }

            clearMapError();
            setRouteSummary("Calculating road route…", false, true);
            try {
                const route = await calculateOsrmRoute(
                    coordinates[0],
                    coordinates[1],
                    coordinates[2],
                    coordinates[3]
                );
                if (requestSequence !== routeRequestSequence) return;
                if (map) {
                    routeLine = L.geoJSON(route.geometry, {
                        style: { color: "#0d6efd", weight: 5, opacity: 0.85 },
                    }).addTo(map);
                    routeBounds = routeLine.getBounds();
                    if (sourceMarker) routeBounds.extend(sourceMarker.getLatLng());
                    if (destinationMarker) routeBounds.extend(destinationMarker.getLatLng());
                    if (routeBounds.isValid()) {
                        map.fitBounds(routeBounds, { padding: [40, 40], maxZoom: 15 });
                    }
                    map.invalidateSize(true);
                }
                setRouteSummary(
                    `Road route: ${Number(route.distance_km).toFixed(2)} km • about ${route.duration_minutes} min.`,
                    false
                );
            } catch (error) {
                if (requestSequence !== routeRequestSequence) return;
                showMapError(error.message);
                setRouteSummary(error.message, true);
            }
        }

        function setSearchLocation(kind, latitude, longitude, name, shouldPreview) {
            const lat = Number(latitude);
            const lng = Number(longitude);
            if (!Number.isFinite(lat) || !Number.isFinite(lng)
                || lat < -90 || lat > 90 || lng < -180 || lng > 180) {
                setRouteSummary("Choose a valid map location.", true);
                return null;
            }

            const isSource = kind === "source";
            const nameInput = isSource ? sourceName : destinationName;
            const latInput = isSource ? sourceLat : destLat;
            const lngInput = isSource ? sourceLng : destLng;
            let marker = isSource ? sourceMarker : destinationMarker;
            const markerName = name || `Map location (${lat.toFixed(5)}, ${lng.toFixed(5)})`;

            locationRevision[kind] += 1;
            nameInput.value = markerName;
            latInput.value = lat.toFixed(6);
            lngInput.value = lng.toFixed(6);

            if (map) {
                if (!marker) {
                    marker = L.marker([lat, lng], {
                        draggable: true,
                        icon: locationMarkerIcon(kind),
                    }).addTo(map);
                    marker.on("dragend", function (event) {
                        const position = event.target.getLatLng();
                        const updatedName = `Map location (${position.lat.toFixed(5)}, ${position.lng.toFixed(5)})`;
                        setSearchLocation(kind, position.lat, position.lng, updatedName);
                    });
                    if (isSource) sourceMarker = marker;
                    else destinationMarker = marker;
                } else {
                    marker.setLatLng([lat, lng]);
                }
                marker.bindPopup(markerName);
                if (!sourceMarker || !destinationMarker) {
                    map.setView([lat, lng], 13);
                }
            }
            if (shouldPreview !== false) updateRoutePreview();
            return locationRevision[kind];
        }

        function clearSearchLocation(kind) {
            locationRevision[kind] += 1;
            const marker = kind === "source" ? sourceMarker : destinationMarker;
            if (marker && map) map.removeLayer(marker);
            if (kind === "source") sourceMarker = null;
            else destinationMarker = null;
            updateRoutePreview();
        }

        async function reverseSearchLocation(kind, latitude, longitude, revision) {
            try {
                const response = await fetch(
                    `/api/maps/reverse?lat=${encodeURIComponent(latitude)}&lng=${encodeURIComponent(longitude)}`
                );
                if (!response.ok) return;
                const location = await response.json();
                if (!location.display_name || locationRevision[kind] !== revision) return;
                const nameInput = kind === "source" ? sourceName : destinationName;
                const marker = kind === "source" ? sourceMarker : destinationMarker;
                nameInput.value = location.display_name;
                if (marker) marker.bindPopup(location.display_name);
            } catch (_error) {
                showMapError("Location name lookup is unavailable. The selected coordinates are still set.");
            }
        }

        bindLocationSearch(
            sourceName,
            sourceLat,
            sourceLng,
            null,
            function (location) {
                setActiveLocation("source");
                setSearchLocation("source", location.lat, location.lng, location.name);
            },
            function () { clearSearchLocation("source"); }
        );
        bindLocationSearch(
            destinationName,
            destLat,
            destLng,
            null,
            function (location) {
                setActiveLocation("destination");
                setSearchLocation("destination", location.lat, location.lng, location.name);
            },
            function () { clearSearchLocation("destination"); }
        );

        document.getElementById("search-select-pickup-map").addEventListener(
            "click", function () { setActiveLocation("source"); }
        );
        document.getElementById("search-select-destination-map").addEventListener(
            "click", function () { setActiveLocation("destination"); }
        );
        sourceName.addEventListener("focus", function () { setActiveLocation("source"); });
        destinationName.addEventListener("focus", function () { setActiveLocation("destination"); });

        if (formEl) {
            formEl.addEventListener("submit", function (event) {
                if (!validSearchCoordinates(readCoordinates())) {
                    event.preventDefault();
                    setRouteSummary(
                        "Select valid pickup and drop-off coordinates from suggestions or directly on the map before searching.",
                        true
                    );
                    sourceName.focus();
                }
            });
        }

        if (typeof L === "undefined") {
            showMapError("The map library could not be loaded. Refresh the page or check your connection.");
            updateRoutePreview();
            return;
        }

        try {
            map = await createMap(mapEl);
        } catch (error) {
            showMapError(error.message);
            updateRoutePreview();
            return;
        }
        if (!map) {
            updateRoutePreview();
            return;
        }
        initializedMaps.add(mapEl);

        map.on("click", function (event) {
            const kind = activeLocation;
            const latitude = event.latlng.lat;
            const longitude = event.latlng.lng;
            const name = `Map location (${latitude.toFixed(5)}, ${longitude.toFixed(5)})`;
            const revision = setSearchLocation(kind, latitude, longitude, name);
            if (revision !== null) {
                reverseSearchLocation(kind, latitude, longitude, revision);
            }
        });

        let resizeTimer = null;
        window.addEventListener("resize", function () {
            window.clearTimeout(resizeTimer);
            resizeTimer = window.setTimeout(function () {
                map.invalidateSize(true);
                if (routeBounds && routeBounds.isValid()) {
                    map.fitBounds(routeBounds, { padding: [40, 40], maxZoom: 15 });
                }
            }, 200);
        });

        const initialCoordinates = readCoordinates();
        const hasPickup = validCoordinatePair(
            initialCoordinates[0], initialCoordinates[1]
        );
        const hasDropoff = validCoordinatePair(
            initialCoordinates[2], initialCoordinates[3]
        );
        if (hasPickup) {
            setSearchLocation(
                "source", initialCoordinates[0], initialCoordinates[1], sourceName.value, false
            );
        }
        if (hasDropoff) {
            setSearchLocation(
                "destination", initialCoordinates[2], initialCoordinates[3], destinationName.value, false
            );
        }
        updateRoutePreview();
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
