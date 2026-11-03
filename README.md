# n8n Rendez-vous — Intégration Home Assistant & Carte Lovelace

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=pyriec&repository=ha-n8n-rdv&category=integration)

Intégration personnalisée **Home Assistant** clé en main permettant de consulter, modifier et **accepter** (ajout dans Google Agenda) ou **refuser** les rendez-vous détectés dans les emails par un serveur **n8n** — avec **stockage sécurisé des identifiants**, prise en charge native des systèmes d'authentification Webhook n8n, et **carte Lovelace embarquée automatiquement**.

---

## Architecture & Sécurité

```text
[Navigateur Web / Application Mobile Home Assistant (Wi-Fi, 4G/5G)]
       │  WebSocket interne Home Assistant uniquement (ZÉRO appel direct vers n8n)
       ▼
[Serveur Home Assistant — Intégration n8n_rdv]
       │  Identifiants stockés dans ConfigEntry (masqués, jamais exposés au client)
       │  HTTPS + Authentification native Webhook n8n + IP fixe du serveur HA
       ├──► GET  /webhook/table-data    (Liste des RDV en attente)
       └──► POST /webhook/rdv-decision  (Validation / édition / refus)
```

- **Authentification native n8n** : compatible directement avec les modes natifs des nœuds Webhook n8n (**Header Auth** avec en-tête `Authorization` par défaut, **Basic Auth**, **JWT / Bearer Token**, ou **IP Whitelist seule**).
- **Stockage sécurisé des secrets** : les identifiants sont saisis via l'interface graphique de Home Assistant (champ mot de passe masqué), stockés dans `ConfigEntry`, automatiquement purgés des diagnostics (`diagnostics.py`), et **jamais transmis au navigateur**.
- **Cloisonnement IP total** : 100 % des requêtes HTTP partent du serveur Home Assistant. Vous pouvez activer l'**IP Whitelist** sur vos Webhooks n8n même lorsque vous validez un rendez-vous depuis votre téléphone en 4G/5G (l'intégration distingue également une erreur de jeton d'un blocage IP Whitelist).
- **Carte Lovelace auto-importée** : le module JavaScript `n8n-rdv-card.js` est servi par l'intégration (`/n8n_rdv_static/n8n-rdv-card.js`) et enregistré automatiquement dans les ressources Lovelace dès le chargement de l'intégration.

---

## Installation via HACS (Recommandé)

1. Ouvrez **HACS** dans Home Assistant.
2. Cliquez sur le menu **⋮** (en haut à droite) → **Dépôts personnalisés** (*Custom repositories*).
3. Renseignez :
   - **Dépôt** : `https://github.com/pyriec/ha-n8n-rdv`
   - **Type / Catégorie** : `Intégration` (*Integration*)
4. Cliquez sur **Ajouter**, recherchez **n8n Rendez-vous**, puis cliquez sur **Télécharger**.
5. **Redémarrez Home Assistant** pour charger l'intégration.

---

## Configuration dans Home Assistant

1. Allez dans **Paramètres → Appareils et services → + Ajouter une intégration**.
2. Recherchez **n8n Rendez-vous**.
3. Renseignez vos paramètres :
   | Champ | Exemple / Défaut | Description |
   | --- | --- | --- |
   | **Nom de l'instance** | `RDV n8n` | Nom affiché pour l'appareil et les entités |
   | **URL de base du serveur n8n** | `https://n8n.example.com` | Adresse racine de votre instance n8n |
   | **Authentification du Webhook n8n** | `Header Auth (natif n8n)` | Mode choisi sur vos nœuds Webhook n8n (`Header Auth`, `Basic Auth`, `JWT / Bearer`, `Aucune`) |
   | **Valeur secrète / Mot de passe / JWT** | `••••••••••••` | Valeur secrète configurée dans l'identifiant n8n |
   | **Nom de l'en-tête HTTP** | `Authorization` | En-tête utilisé par défaut par `Header Auth` dans n8n |
   | **Chemin du Webhook liste (GET)** | `/webhook/table-data` | Endpoint GET renvoyant les RDV `pending` |
   | **Chemin du Webhook décision (POST)** | `/webhook/rdv-decision` | Endpoint POST d'acceptation / refus |
   | **Intervalle de rafraîchissement** | `120` s | Fréquence de lecture côté serveur (15 à 3600 s) |
   | **Vérifier le certificat SSL** | Activé | Désactivez uniquement en cas de certificat auto-signé local |

---

## Ajouter la carte sur votre Tableau de bord

La carte est **déjà importée automatiquement** par l'intégration :

1. Ouvrez votre tableau de bord → **Modifier** → **+ Ajouter une carte**.
2. Choisissez **Rendez-vous n8n** dans la liste des cartes (le capteur est détecté automatiquement).

Ou en YAML minimaliste :

```yaml
type: custom:n8n-rdv-card
title: Rendez-vous détectés
show_empty: true
```

*(Optionnel : si vous avez configuré plusieurs boîtes mail / instances `n8n_rdv`, sélectionnez le capteur souhaité dans l'éditeur visuel de la carte ou via `entity: sensor.rdv_n8n_en_attente`.)*

---

## Entités & Actions créées

### Entités (regroupées dans un appareil dédié)
- `sensor.<nom>_en_attente` : nombre de rendez-vous en attente + attribut `appointments` consommé par la carte.
- `sensor.<nom>_derniere_synchronisation` *(diagnostic)* : horodatage de la dernière synchronisation réussie avec n8n.
- `button.<nom>_rafraichir` : bouton permettant de déclencher une synchronisation immédiate.

### Actions Home Assistant
- `n8n_rdv.decide` : accepte (`accept`) ou refuse (`decline`) un rendez-vous via le serveur Home Assistant, avec surcharge optionnelle (`title`, `date`, `start_time`, `end_time`, `all_day`, `location`, `notes`).
- `n8n_rdv.refresh` : force la mise à jour immédiate depuis n8n.
