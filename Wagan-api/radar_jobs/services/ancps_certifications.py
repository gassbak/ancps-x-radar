"""Scraping des fiches visibles dans l'annuaire public ANCPS."""
import asyncio
import logging
import re
import unicodedata
from urllib.parse import urljoin, urlparse

import requests
from asgiref.sync import sync_to_async
from bs4 import BeautifulSoup
from django.db import transaction
from django.utils import timezone

from radar_jobs.models import ANCPSCertification

logger = logging.getLogger(__name__)

ANCPS_CATALOG_URL = "https://ancps-senegal.vercel.app/annuaire"
ANCPS_SITE_URL = "https://ancps-senegal.vercel.app"
ANCPS_CERTIFICATIONS_API_URL = "https://ancps-senegal.onrender.com/api/certifications"
ANCPS_API_PAGE_SIZE = 100
DETAIL_PATH = re.compile(r"^/certification/([^/]+)/?$")
DETAIL_FIELDS = {
    "type": "type",
    "nature": "nature",
    "sigle": "sigle",
    "domaine": "domaine",
    "sous domaine": "sousDomaine",
    "niveau d entree": "niveauEntree",
    "niveau de sortie": "niveauSortie",
    "niveau entree": "niveauEntree",
    "niveau sortie": "niveauSortie",
    "niveau": "niveauSortie",
    "organisme": "organisme",
    "organisme certificateur": "organisme",
    "lieu": "lieu",
    "region": "lieu",
    "pays": "lieu",
    "modalite": "modalite",
    "duree": "duree",
    "volume horaire": "volumeHoraire",
    "public cible": "publicCible",
    "conditions d acces": "conditionsAcces",
    "objectifs": "objectifs",
    "competences": "competences",
    "competences visees": "competences",
    "competences libres": "competencesLibres",
    "metiers associes": "metiers",
    "etablissements": "etablissements",
    "statut de verification": "statutVerification",
}


def _normalize_label(value):
    value = value.strip().lower().replace("’", "'")
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^a-z0-9 ]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def extract_certification_links(html):
    """Retourne les URL des fiches liées depuis la page de l'annuaire."""
    soup = BeautifulSoup(html, "html.parser")
    links = {}
    for anchor in soup.select('a[href*="/certification/"]'):
        href = urljoin(ANCPS_SITE_URL, anchor.get("href", ""))
        path = urlparse(href).path
        match = DETAIL_PATH.match(path)
        if match:
            links.setdefault(match.group(1), href)
    return links


def parse_certification_detail(html, source_id, source_url):
    """Extrait les données visibles d'une fiche ANCPS rendue dans le navigateur."""
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.select("script, style, nav, footer, header, noscript"):
        element.decompose()

    title_node = soup.select_one("main h1, article h1, h1")
    if not title_node:
        raise ValueError(f"Titre de certification absent pour {source_id}")
    title = _clean_text(title_node.get_text(" ", strip=True))
    payload = {
        "_id": source_id,
        "id": source_id,
        "title": title,
        "description": "",
        "sourceUrl": source_url,
        "published": True,
    }

    for label in soup.select("main p"):
        field = DETAIL_FIELDS.get(_normalize_label(label.get_text(" ", strip=True)))
        value_node = label.find_next_sibling("p")
        if field and value_node:
            value = _clean_text(value_node.get_text(" ", strip=True))
            if value and _normalize_label(value) not in {"non renseigne", "non renseignee"}:
                payload[field] = value

    for row in soup.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) < 2:
            continue
        field = DETAIL_FIELDS.get(_normalize_label(cells[0].get_text(" ", strip=True)))
        value = _clean_text(cells[1].get_text(" ", strip=True))
        if field and value:
            payload[field] = value

    for heading in soup.select("main h2"):
        heading_label = _normalize_label(heading.get_text(" ", strip=True))
        section = heading.find_parent("section")
        if not section:
            continue
        paragraphs = [
            _clean_text(element.get_text(" ", strip=True))
            for element in section.select("p, li")
        ]
        paragraphs = [
            text for text in paragraphs
            if text and _normalize_label(text) not in {
                "les objectifs de cette certification ne sont pas encore renseignes",
                "competences associees a cette certification",
                "aucun bloc de competences renseigne",
            }
        ]
        if heading_label == "presentation" and paragraphs:
            payload["description"] = paragraphs[0]
        elif heading_label == "objectifs de la formation" and paragraphs:
            payload["objectifs"] = paragraphs
        elif heading_label == "blocs de competences" and paragraphs:
            payload["competences"] = paragraphs

    verification_labels = {
        _normalize_label(text)
        for text in soup.select_one("body").stripped_strings
    }
    if "verifiee" in verification_labels:
        payload["statutVerification"] = "Vérifiée"
    elif "non verifiee" in verification_labels:
        payload["statutVerification"] = "Non vérifiée"

    return payload


async def _get_rendered_html(page, is_listing=False):
    for _ in range(40):
        html = await page.get_content()
        has_content = (
            bool(extract_certification_links(html))
            if is_listing
            else bool(BeautifulSoup(html, "html.parser").select_one("main h1, article h1, h1"))
        )
        if has_content:
            return html
        await asyncio.sleep(0.5)
    raise RuntimeError("Le contenu de l'annuaire ANCPS ne s'est pas chargé.")


def _save_certifications(records, replace_all):
    with transaction.atomic():
        for record in records:
            ANCPSCertification.objects.update_or_create(
                source_id=record["source_id"],
                defaults={
                    "source_url": record["source_url"],
                    "title": record["title"],
                    "payload": record["payload"],
                },
            )
        if replace_all:
            ANCPSCertification.objects.exclude(
                source_id__in=[record["source_id"] for record in records]
            ).delete()


def _fetch_ancps_certifications(limit=None):
    records = []
    page = 1
    expected_total = None
    expected_count = None
    while expected_count is None or len(records) < expected_count:
        page_size = min(ANCPS_API_PAGE_SIZE, limit) if limit is not None else ANCPS_API_PAGE_SIZE
        response = requests.get(
            ANCPS_CERTIFICATIONS_API_URL,
            params={"published": "true", "page": page, "limit": page_size},
            timeout=60,
        )
        response.raise_for_status()
        try:
            result = response.json()
        except ValueError as exc:
            raise RuntimeError("L'API ANCPS n'a pas renvoyé de JSON valide.") from exc

        page_records = result.get("data") if isinstance(result, dict) else None
        pagination = result.get("pagination") if isinstance(result, dict) else None
        if not isinstance(page_records, list) or not isinstance(pagination, dict):
            raise RuntimeError("La réponse de l'API ANCPS ne contient pas les données attendues.")

        total = pagination.get("total")
        if not isinstance(total, int) or total < 0:
            raise RuntimeError("La réponse de l'API ANCPS ne contient pas un total valide.")
        if expected_total is None:
            expected_total = total
            if expected_total == 0:
                raise RuntimeError("L'API ANCPS n'a renvoyé aucune certification publiée.")
            expected_count = min(expected_total, limit) if limit is not None else expected_total
        elif total != expected_total:
            raise RuntimeError("Le nombre de certifications ANCPS a changé pendant le téléchargement.")

        for item in page_records:
            if len(records) >= expected_count:
                break
            if not isinstance(item, dict):
                raise RuntimeError("L'API ANCPS a renvoyé une fiche invalide.")
            source_id = str(item.get("_id") or item.get("id") or "").strip()
            title = item.get("title")
            if not source_id or not isinstance(title, str) or not title.strip():
                raise RuntimeError("Une fiche ANCPS ne possède pas d'identifiant ou de titre.")
            payload = {
                **item,
                "_id": source_id,
                "id": source_id,
                "title": title.strip(),
                "sourceUrl": item.get("sourceUrl")
                or f"{ANCPS_SITE_URL}/certification/{source_id}",
            }
            records.append({
                "source_id": source_id,
                "source_url": payload["sourceUrl"],
                "title": payload["title"],
                "payload": payload,
            })

        if not page_records and len(records) < expected_count:
            raise RuntimeError("L'API ANCPS a renvoyé une liste incomplète.")
        page += 1

    if len(records) != expected_count:
        raise RuntimeError(
            f"L'API ANCPS a renvoyé {len(records)} fiche(s) sur {expected_count} attendue(s)."
        )
    return records, expected_total


async def scrape_ancps_certifications(limit=None):
    """Récupère les certifications publiées via l'API ANCPS."""
    records, total_found = await asyncio.to_thread(_fetch_ancps_certifications, limit)
    await sync_to_async(_save_certifications, thread_sensitive=True)(
        records, replace_all=limit is None
    )
    return {
        "total_found": total_found,
        "scraped": len(records),
        "updated_at": timezone.now().isoformat(),
    }
