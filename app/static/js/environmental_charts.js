(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        const dataEl = document.getElementById("env-chart-data");
        if (!dataEl || typeof Chart === "undefined") return;

        const payload = JSON.parse(dataEl.textContent);

        const monthlyCanvas = document.getElementById("monthlyImpactChart");
        if (monthlyCanvas) {
            new Chart(monthlyCanvas, {
                type: "bar",
                data: {
                    labels: payload.monthly.labels,
                    datasets: [
                        {
                            label: "Estimated CO₂ Reduced (kg)",
                            data: payload.monthly.co2_kg,
                            backgroundColor: "rgba(25, 135, 84, 0.75)",
                            borderRadius: 4,
                        },
                        {
                            label: "Estimated Fuel Saved (L)",
                            data: payload.monthly.fuel_l,
                            backgroundColor: "rgba(13, 110, 253, 0.65)",
                            borderRadius: 4,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: { y: { beginAtZero: true } },
                },
            });
        }

        const yearlyCanvas = document.getElementById("yearlyImpactChart");
        if (yearlyCanvas) {
            new Chart(yearlyCanvas, {
                type: "bar",
                data: {
                    labels: payload.yearly.labels,
                    datasets: [
                        {
                            label: "Estimated CO₂ Reduced (kg)",
                            data: payload.yearly.co2_kg,
                            backgroundColor: "rgba(32, 201, 151, 0.8)",
                            borderRadius: 4,
                        },
                        {
                            label: "Estimated Fuel Saved (L)",
                            data: payload.yearly.fuel_l,
                            backgroundColor: "rgba(255, 193, 7, 0.75)",
                            borderRadius: 4,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: { y: { beginAtZero: true } },
                },
            });
        }

        const overallCanvas = document.getElementById("overallImpactChart");
        if (overallCanvas) {
            const hasPoints = payload.overall.cumulative_labels.length > 0;
            new Chart(overallCanvas, {
                type: "line",
                data: {
                    labels: hasPoints ? payload.overall.cumulative_labels : ["No completed rides"],
                    datasets: [
                        {
                            label: "Cumulative Estimated CO₂ Reduced (kg)",
                            data: hasPoints ? payload.overall.cumulative_co2_kg : [0],
                            borderColor: "#198754",
                            backgroundColor: "rgba(25, 135, 84, 0.15)",
                            fill: true,
                            tension: 0.25,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: { y: { beginAtZero: true } },
                },
            });
        }
    });
})();
