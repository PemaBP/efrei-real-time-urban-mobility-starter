"""Dashboard métier Streamlit : toutes les données viennent de l'API FastAPI."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import plotly.express as px
import pydeck as pdk
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
PARIS_TZ = "Europe/Paris"

# Niveaux de batterie (cahier des charges) : critique < 20 %, faible 20-40 %, correct >= 40 %
LABELS = {"critical": "Critique (< 20 %)", "low": "Faible (20-40 %)", "ok": "Correct (≥ 40 %)"}
COLORS = {"critical": "#d62728", "low": "#ff9f1c", "ok": "#2ca02c"}
RGB = {"critical": [214, 39, 40], "low": [255, 159, 28], "ok": [44, 160, 44]}
STATUS_LABELS = {"available": "Disponible", "reserved": "Réservé", "disabled": "Désactivé"}
PERIODS = {
    "Tout l'historique": None,
    "Dernière heure": timedelta(hours=1),
    "24 dernières heures": timedelta(hours=24),
    "7 derniers jours": timedelta(days=7),
}
MAP_LIMIT = 6000

st.set_page_config(page_title="Urban Mobility Intelligence", page_icon="🚲", layout="wide")


class ApiError(Exception):
    """L'API est injoignable ou a renvoyé une erreur."""


@st.cache_data(ttl=20, show_spinner=False)
def _cached_get(path: str, params: tuple) -> Any:
    try:
        response = requests.get(f"{API_URL}{path}", params=dict(params), timeout=15)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(str(exc)) from exc


def api_get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Appelle l'API ; les filtres vides (None) sont ignorés, les booléens envoyés en minuscules."""
    clean = tuple(
        sorted(
            (k, str(v).lower() if isinstance(v, bool) else v)
            for k, v in (params or {}).items()
            if v is not None
        )
    )
    return _cached_get(path, clean)


def battery_level(value: float) -> str:
    return "critical" if value < 20 else "low" if value < 40 else "ok"


# ------------------------------------------------------------------ filtres
def sidebar_filters() -> tuple[dict[str, Any], datetime | None, bool]:
    st.sidebar.header("Filtres")
    only_critical = st.sidebar.checkbox("🔴 Batterie critique uniquement (< 20 %)")
    battery = st.sidebar.slider("Batterie (%)", 0, 100, (0, 100), disabled=only_critical)
    range_km = st.sidebar.slider("Autonomie (km)", 0, 100, (0, 100))
    availability = st.sidebar.selectbox("Disponibilité", ["Tous", "Disponibles", "Indisponibles"])
    types = ["Tous"] + api_get("/vehicle-types")
    vehicle_type = st.sidebar.selectbox("Type de véhicule", types)
    period = st.sidebar.selectbox("Période (graphiques d'évolution)", list(PERIODS))

    st.sidebar.divider()
    auto = st.sidebar.checkbox("Actualisation automatique (60 s)")
    if st.sidebar.button("🔄 Actualiser maintenant"):
        st.cache_data.clear()

    params: dict[str, Any] = {
        # Les bornes max de l'API sont EXCLUES : critique = battery_max=20 (< 20 %)
        "battery_min": battery[0] if battery[0] > 0 and not only_critical else None,
        "battery_max": 20 if only_critical else (battery[1] + 0.05 if battery[1] < 100 else None),
        "range_min_km": range_km[0] if range_km[0] > 0 else None,
        "range_max_km": range_km[1] + 0.005 if range_km[1] < 100 else None,
        "available": {"Tous": None, "Disponibles": True, "Indisponibles": False}[availability],
        "vehicle_type": None if vehicle_type == "Tous" else vehicle_type,
    }
    delta = PERIODS[period]
    since = (datetime.now(timezone.utc) - delta).replace(second=0, microsecond=0) if delta else None
    return params, since, auto


# ------------------------------------------------------------------ rendu
def render_kpis(kpis: dict[str, Any]) -> None:
    def fmt(value: Any, unit: str = "") -> str:
        return "—" if value is None else f"{value:g}{unit}"

    cols = st.columns(7)
    cols[0].metric("Véhicules", kpis["total_vehicles"])
    cols[1].metric("Disponibles", kpis["available_vehicles"])
    cols[2].metric("Batterie moyenne", fmt(kpis["avg_battery_percent"], " %"))
    cols[3].metric("🔴 Critiques (< 20 %)", kpis["critical_vehicles"])
    cols[4].metric("Désactivés", kpis["disabled_vehicles"])
    cols[5].metric("Réservés", kpis["reserved_vehicles"])
    cols[6].metric("Autonomie moyenne", fmt(kpis["avg_range_km"], " km"))
    st.caption(
        "Disponibilité estimée = ni désactivé ni réservé (pas une garantie commerciale). "
        "Le flux Dott `free_bike_status` ne liste que des véhicules libres : "
        "désactivés et réservés valent donc 0 dans les données observées."
    )


def render_charts(params: dict[str, Any], history: list[dict[str, Any]]) -> None:
    c1, c2, c3 = st.columns(3)

    battery = pd.DataFrame(api_get("/charts/battery-distribution", params))
    battery["Niveau"] = battery["bucket_start"].map(lambda b: LABELS[battery_level(b)])
    fig = px.bar(
        battery, x="label", y="count", color="Niveau",
        color_discrete_map={LABELS[k]: COLORS[k] for k in LABELS},
        labels={"label": "Batterie (%)", "count": "Véhicules"},
        title="Répartition des niveaux de batterie",
    )
    fig.update_layout(legend_title_text="", legend=dict(orientation="h", y=-0.3))
    c1.plotly_chart(fig, use_container_width=True)

    ranges = pd.DataFrame(api_get("/charts/range-distribution", params))
    fig = px.bar(
        ranges, x="label", y="count",
        labels={"label": "Autonomie (km)", "count": "Véhicules"},
        title="Distribution des autonomies",
    )
    c2.plotly_chart(fig, use_container_width=True)

    status = pd.DataFrame(api_get("/charts/status", params))
    status["Statut"] = status["status"].map(STATUS_LABELS)
    fig = px.pie(status, names="Statut", values="count", hole=0.4, title="Répartition des statuts")
    c3.plotly_chart(fig, use_container_width=True)

    st.subheader("Évolution de la flotte")
    st.caption("Agrégats de toute la flotte à chaque ingestion (non affectés par les filtres ci-contre).")
    if len(history) < 2:
        st.info("Il faut au moins 2 ingestions pour tracer une évolution (lancez `python -m data_pipeline.run`).")
        return
    hist = pd.DataFrame(history)
    hist["ingested_at"] = pd.to_datetime(hist["ingested_at"], utc=True).dt.tz_convert(PARIS_TZ)
    h1, h2 = st.columns(2)
    h1.plotly_chart(
        px.line(
            hist, x="ingested_at", y="avg_battery_percent", markers=True,
            labels={"ingested_at": "Ingestion", "avg_battery_percent": "Batterie moyenne (%)"},
            title="Batterie moyenne",
        ),
        use_container_width=True,
    )
    h2.plotly_chart(
        px.line(
            hist, x="ingested_at", y="critical_vehicles", markers=True,
            labels={"ingested_at": "Ingestion", "critical_vehicles": "Véhicules critiques"},
            title="Véhicules critiques (< 20 %)",
        ),
        use_container_width=True,
    )


def render_map(params: dict[str, Any], total: int) -> None:
    st.subheader("Carte des véhicules")
    vehicles = api_get("/vehicles", {**params, "limit": MAP_LIMIT})
    df = pd.DataFrame(vehicles)
    df["color"] = df["battery_level"].map(RGB)
    layer = pdk.Layer(
        "ScatterplotLayer",
        id="vehicles",
        data=df[["bike_id", "lat", "lon", "battery_percent", "range_km", "color"]],
        get_position=["lon", "lat"],
        get_fill_color="color",
        get_radius=40,
        radius_min_pixels=3,
        radius_max_pixels=12,
        opacity=0.85,
        pickable=True,
    )
    deck = pdk.Deck(
        layers=[layer],
        initial_view_state=pdk.ViewState(latitude=48.8566, longitude=2.3522, zoom=11),
        map_provider="carto",
        map_style="light",
        tooltip={"html": "<b>{bike_id}</b><br/>Batterie : {battery_percent} %<br/>Autonomie : {range_km} km"},
    )
    st.markdown("🔴 Critique (< 20 %) &nbsp; 🟠 Faible (20-40 %) &nbsp; 🟢 Correct (≥ 40 %) &nbsp;— cliquez sur un point.")
    event = st.pydeck_chart(deck, on_select="rerun", selection_mode="single-object", key="vehicle_map")
    if len(df) < total:
        st.caption(f"Carte limitée aux {len(df)} véhicules les plus faibles en batterie (sur {total}).")

    selected = None
    try:
        objects = event.selection.get("objects", {}).get("vehicles", [])
        selected = objects[0]["bike_id"] if objects else None
    except (AttributeError, KeyError, IndexError):
        selected = None
    if selected:
        detail = api_get(f"/vehicles/{selected}")
        st.markdown(f"**Fiche du véhicule** `{detail['bike_id']}`")
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Batterie", f"{detail['battery_percent']:g} %")
        d2.metric("Autonomie", f"{detail['range_km']:g} km")
        d3.metric("Niveau", LABELS[detail["battery_level"]])
        d4.metric("Disponible", "Oui" if detail["is_available"] else "Non")
        reported = pd.Timestamp(detail["last_reported_at"]).tz_convert(PARIS_TZ)
        st.caption(
            f"Type : {detail['vehicle_type_id']} · Position : {detail['lat']:.5f}, {detail['lon']:.5f} · "
            f"Dernière remontée : {reported:%d/%m/%Y %H:%M}"
        )
    else:
        st.caption("Aucun véhicule sélectionné.")

    with st.expander(f"Liste des véhicules ({min(len(df), 1000)} premiers, triés par batterie croissante)"):
        table = pd.DataFrame(vehicles[:1000])[
            ["bike_id", "battery_percent", "range_km", "battery_level", "is_available", "lat", "lon"]
        ]
        table["battery_level"] = table["battery_level"].map(LABELS)
        st.dataframe(
            table.rename(columns={
                "bike_id": "Identifiant", "battery_percent": "Batterie (%)", "range_km": "Autonomie (km)",
                "battery_level": "Niveau", "is_available": "Disponible", "lat": "Latitude", "lon": "Longitude",
            }),
            use_container_width=True, hide_index=True,
        )


def render_dashboard(params: dict[str, Any], since: datetime | None) -> None:
    try:
        kpis = api_get("/kpis", params)
        history = api_get("/charts/history", {"since": since.isoformat() if since else None, "limit": 500})

        last = kpis.get("last_ingested_at")
        header = "Dernière ingestion : "
        header += f"**{pd.Timestamp(last).tz_convert(PARIS_TZ):%d/%m/%Y %H:%M:%S}** (heure de Paris)" if last else "aucune"
        if history and history[-1].get("temperature_c") is not None:
            header += f" · 🌡️ {history[-1]['temperature_c']:g} °C à Paris"
        st.markdown(header)

        render_kpis(kpis)
        if kpis["total_vehicles"] == 0:
            st.info("Aucun véhicule ne correspond aux filtres sélectionnés.")
            return
        render_charts(params, history)
        render_map(params, kpis["total_vehicles"])
    except ApiError as exc:
        st.error(f"API injoignable ({API_URL}) : {exc}")


def main() -> None:
    st.title("🚲 Real-Time Urban Mobility Intelligence")
    st.caption("Vélos Dott en libre-service à Paris · données Dott GBFS et Open-Meteo")
    try:
        params, since, auto = sidebar_filters()
    except ApiError as exc:
        st.error(f"API injoignable ({API_URL}) : {exc}. Lancez `uvicorn backend.main:app --port 8000`.")
        st.stop()
    # Le fragment se rafraîchit seul (sans recharger la page) quand l'actualisation automatique est active
    body = st.fragment(render_dashboard, run_every=60 if auto else None)
    body(params, since)


main()