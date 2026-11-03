/**
 * n8n-rdv-card.js — Carte Lovelace intégrée à l'intégration Home Assistant `n8n_rdv`
 *
 * Sécurité & Architecture :
 *   - Chargée automatiquement par l'intégration `n8n_rdv` (aucune ressource manuelle requise).
 *   - ZÉRO appel HTTP direct (ni fetch, ni XMLHttpRequest) depuis le navigateur ou l'app mobile.
 *   - Lecture : via les attributs du capteur `sensor.*` créé par l'intégration `n8n_rdv`.
 *   - Écriture / Rafraîchissement : via les actions natives `n8n_rdv.decide` et `n8n_rdv.refresh`
 *     exécutées exclusivement par le serveur Home Assistant avec le jeton secret chiffré.
 */

const CARD_VERSION = '1.0.1';

function findN8nRdvSensors(hass) {
  if (!hass || !hass.states) return [];
  return Object.entries(hass.states)
    .filter(
      ([entityId, stateObj]) =>
        entityId.startsWith('sensor.') &&
        stateObj?.attributes?.integration === 'n8n_rdv' &&
        Array.isArray(stateObj?.attributes?.appointments)
    )
    .map(([entityId, stateObj]) => ({
      entity_id: entityId,
      name: stateObj.attributes?.friendly_name || entityId,
    }));
}

function findDefaultEntity(hass) {
  const sensors = findN8nRdvSensors(hass);
  return sensors.length > 0 ? sensors[0].entity_id : '';
}

class N8nRdvCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._hass = null;
    this._config = null;
    this._editingUids = new Set();
    this._drafts = new Map();
    this._busyUids = new Map(); // uid -> 'accept' | 'decline'
    this._resolvedOptimistic = new Set();
    this._isRefreshing = false;
    this._errorBanner = '';
    this._lastStateSignature = '';
  }

  static getConfigElement() {
    return document.createElement('n8n-rdv-card-editor');
  }

  static getStubConfig(hass, entities, entitiesFallback) {
    if (typeof registerCard === 'function') registerCard();
    const entity =
      (Array.isArray(entities) &&
        entities.find(
          (id) => typeof id === 'string' && id.startsWith('sensor.') && id.includes('rdv')
        )) ||
      findDefaultEntity(hass);
    return {
      type: 'custom:n8n-rdv-card',
      title: 'Rendez-vous détectés',
      entity: entity || '',
      show_empty: true,
    };
  }

  setConfig(config) {
    if (!config) {
      throw new Error('Configuration invalide');
    }
    this._config = {
      title: config.title ?? 'Rendez-vous détectés',
      entity: config.entity || '',
      show_empty: config.show_empty !== false,
    };
    this._lastStateSignature = '';
    this._render();
  }

  _resolveEntityId() {
    if (this._config?.entity) return this._config.entity;
    return findDefaultEntity(this._hass);
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;

    const entityId = this._resolveEntityId();
    const stateObj = entityId ? hass?.states?.[entityId] : null;
    const sig = stateObj
      ? `${entityId}|${stateObj.state}|${stateObj.attributes?.updated_at || ''}|${JSON.stringify(
          (stateObj.attributes?.appointments || []).map(
            (a) => `${a.uid}:${a.status}:${a.dtstart}:${a.title}`
          )
        )}`
      : `missing:${entityId}`;

    if (sig !== this._lastStateSignature) {
      this._lastStateSignature = sig;
      const activeUids = new Set(
        (stateObj?.attributes?.appointments || []).map((a) => a?.uid).filter(Boolean)
      );
      for (const uid of Array.from(this._resolvedOptimistic)) {
        if (!activeUids.has(uid)) {
          this._resolvedOptimistic.delete(uid);
          this._drafts.delete(uid);
          this._editingUids.delete(uid);
          this._busyUids.delete(uid);
        }
      }
      this._render();
    }
  }

  getCardSize() {
    const list = this._getVisibleAppointments();
    return Math.max(2, 1 + list.length * 3);
  }

  _getVisibleAppointments() {
    const entityId = this._resolveEntityId();
    const stateObj = entityId ? this._hass?.states?.[entityId] : null;
    const raw = Array.isArray(stateObj?.attributes?.appointments)
      ? stateObj.attributes.appointments
      : [];
    return raw.filter((item) => item && item.uid && !this._resolvedOptimistic.has(item.uid));
  }

  _escapeHtml(val) {
    return String(val ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  _extractDateAndTimes(rdv) {
    const dtstart = String(rdv.dtstart || '').trim();
    const dtend = String(rdv.dtend || '').trim();
    const dateMatch = dtstart.match(/^(\d{4}-\d{2}-\d{2})/);
    const date = dateMatch ? dateMatch[1] : '';

    const startMatch = dtstart.match(/T(\d{2}:\d{2})/);
    const endMatch = dtend.match(/T(\d{2}:\d{2})/);
    const allDay = Boolean(rdv.all_day) || !startMatch;

    return {
      title: String(rdv.title || ''),
      date,
      start_time: allDay ? '' : startMatch ? startMatch[1] : '',
      end_time: allDay ? '' : endMatch ? endMatch[1] : '',
      all_day: allDay,
      location: String(rdv.location || ''),
      notes: String(rdv.notes || ''),
    };
  }

  _getDraft(rdv) {
    if (!this._drafts.has(rdv.uid)) {
      this._drafts.set(rdv.uid, this._extractDateAndTimes(rdv));
    }
    return this._drafts.get(rdv.uid);
  }

  _plusOneHour(hhmm) {
    const m = String(hhmm || '').match(/^([01]?\d|2[0-3]):([0-5]\d)$/);
    if (!m) return '';
    const nextH = (parseInt(m[1], 10) + 1) % 24;
    if (nextH < parseInt(m[1], 10)) return '23:59';
    return `${String(nextH).padStart(2, '0')}:${m[2]}`;
  }

  _formatUpdatedAt(isoStr) {
    if (!isoStr) return '';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return '';
    return d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  _formatReceivedAt(isoStr) {
    if (!isoStr) return '';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr);
    return d.toLocaleDateString('fr-FR', {
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  async _handleManualRefresh() {
    if (!this._hass || !this._config || this._isRefreshing) return;
    const entityId = this._resolveEntityId();
    const stateObj = entityId ? this._hass?.states?.[entityId] : null;
    const entryId = stateObj?.attributes?.entry_id;

    this._isRefreshing = true;
    this._errorBanner = '';
    this._render();

    try {
      const data = {};
      if (entityId) data.entity_id = entityId;
      if (entryId) data.entry_id = entryId;
      await this._hass.callService('n8n_rdv', 'refresh', data);
    } catch (err) {
      this._errorBanner = `Impossible de rafraîchir les rendez-vous : ${err?.message || err}`;
    } finally {
      setTimeout(() => {
        this._isRefreshing = false;
        this._render();
      }, 600);
    }
  }

  _toggleEdit(rdv) {
    if (this._editingUids.has(rdv.uid)) {
      this._editingUids.delete(rdv.uid);
    } else {
      this._getDraft(rdv);
      this._editingUids.add(rdv.uid);
    }
    this._render();
  }

  async _submitDecision(rdv, decision) {
    if (!this._hass || !this._config || this._busyUids.has(rdv.uid)) return;

    const entityId = this._resolveEntityId();
    const stateObj = entityId ? this._hass?.states?.[entityId] : null;
    const entryId = stateObj?.attributes?.entry_id;

    this._errorBanner = '';
    this._busyUids.set(rdv.uid, decision);
    this._render();

    const payload = {
      uid: rdv.uid,
      decision,
    };
    if (entityId) payload.entity_id = entityId;
    if (entryId) payload.entry_id = entryId;

    if (decision === 'accept' && this._drafts.has(rdv.uid)) {
      const d = this._drafts.get(rdv.uid);
      payload.title = d.title || rdv.title || 'Rendez-vous';
      payload.date = d.date || '';
      payload.all_day = Boolean(d.all_day);
      payload.start_time = d.all_day ? '' : d.start_time || '';
      payload.end_time = d.all_day ? '' : d.end_time || '';
      payload.location = d.location ?? '';
      payload.notes = d.notes ?? '';
    }

    try {
      await this._hass.callService('n8n_rdv', 'decide', payload);
      this._busyUids.delete(rdv.uid);
      this._resolvedOptimistic.add(rdv.uid);
      this._editingUids.delete(rdv.uid);
      this._render();
    } catch (err) {
      this._busyUids.delete(rdv.uid);
      this._errorBanner = `Erreur lors du traitement via l'intégration n8n_rdv : ${
        err?.message || err
      }`;
      this._render();
    }
  }

  _bindEvents(appointments) {
    const byUid = new Map(appointments.map((a) => [a.uid, a]));

    const refreshBtn = this.shadowRoot.querySelector('[data-action="refresh"]');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => this._handleManualRefresh());
    }

    this.shadowRoot.querySelectorAll('[data-action="toggle-edit"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const rdv = byUid.get(btn.dataset.uid);
        if (rdv) this._toggleEdit(rdv);
      });
    });

    this.shadowRoot.querySelectorAll('[data-action="accept"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const rdv = byUid.get(btn.dataset.uid);
        if (rdv) this._submitDecision(rdv, 'accept');
      });
    });

    this.shadowRoot.querySelectorAll('[data-action="decline"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const rdv = byUid.get(btn.dataset.uid);
        if (rdv) this._submitDecision(rdv, 'decline');
      });
    });

    this.shadowRoot.querySelectorAll('[data-draft-field]').forEach((input) => {
      const uid = input.dataset.uid;
      const field = input.dataset.draftField;
      const rdv = byUid.get(uid);
      if (!rdv) return;

      const handler = (ev) => {
        const draft = this._getDraft(rdv);
        if (field === 'all_day') {
          draft.all_day = Boolean(ev.target.checked);
          this._render();
          return;
        }
        draft[field] = ev.target.value;
        if (field === 'start_time' && draft.start_time) {
          const wasAllDay = draft.all_day;
          draft.all_day = false;
          if (!draft.end_time) {
            draft.end_time = this._plusOneHour(draft.start_time);
          }
          if (wasAllDay) {
            const allDayCheckbox = this.shadowRoot.querySelector(
              `input[data-uid="${CSS.escape(uid)}"][data-draft-field="all_day"]`
            );
            const endInput = this.shadowRoot.querySelector(
              `input[data-uid="${CSS.escape(uid)}"][data-draft-field="end_time"]`
            );
            if (allDayCheckbox) allDayCheckbox.checked = false;
            if (endInput && !endInput.value) endInput.value = draft.end_time;
          }
        }
      };

      input.addEventListener(field === 'all_day' ? 'change' : 'input', handler);
    });
  }

  _render() {
    if (!this.shadowRoot || !this._config) return;

    const entityId = this._resolveEntityId();
    const stateObj = entityId ? this._hass?.states?.[entityId] : null;
    const appointments = this._getVisibleAppointments();

    if (!stateObj && this._hass) {
      this.shadowRoot.innerHTML = `
        <style>${this._styles()}</style>
        <ha-card>
          <div class="card-header">
            <div class="title-wrap">
              <span class="title">${this._escapeHtml(this._config.title)}</span>
            </div>
          </div>
          <div class="missing-entity">
            ${
              entityId
                ? `Entité <code>${this._escapeHtml(entityId)}</code> introuvable.`
                : `Aucune instance configurée pour l'intégration <strong>n8n Rendez-vous</strong>.`
            }<br/>
            Configurez l'intégration dans <em>Paramètres → Appareils et services → Ajouter une intégration → n8n Rendez-vous</em>.
          </div>
        </ha-card>
      `;
      return;
    }

    if (appointments.length === 0 && !this._config.show_empty) {
      this.shadowRoot.innerHTML = '';
      return;
    }

    const updatedLabel = this._formatUpdatedAt(stateObj?.attributes?.updated_at);

    this.shadowRoot.innerHTML = `
      <style>${this._styles()}</style>
      <ha-card>
        <div class="card-header">
          <div class="title-wrap">
            <span class="title">${this._escapeHtml(this._config.title)}</span>
            <span class="count-badge ${appointments.length > 0 ? 'has-items' : ''}">
              ${appointments.length}
            </span>
          </div>
          <div class="header-actions">
            ${
              updatedLabel
                ? `<span class="sync-time" title="Dernière synchro via le serveur Home Assistant">MAJ ${this._escapeHtml(updatedLabel)}</span>`
                : ''
            }
            <button
              class="icon-btn ${this._isRefreshing ? 'spinning' : ''}"
              data-action="refresh"
              title="Rafraîchir depuis n8n (via serveur HA)"
              aria-label="Rafraîchir"
            >
              <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                <path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/>
              </svg>
            </button>
          </div>
        </div>

        ${
          this._errorBanner
            ? `<div class="alert-error">${this._escapeHtml(this._errorBanner)}</div>`
            : ''
        }

        <div class="card-body">
          ${
            appointments.length === 0
              ? `
                <div class="empty-state">
                  <div class="empty-icon">✓</div>
                  <div class="empty-title">Aucun rendez-vous en attente</div>
                  <div class="empty-sub">Les nouvelles invitations détectées par n8n apparaîtront ici automatiquement.</div>
                </div>
              `
              : appointments.map((rdv) => this._renderAppointment(rdv)).join('')
          }
        </div>
      </ha-card>
    `;

    this._bindEvents(appointments);
  }

  _renderAppointment(rdv) {
    const isIcs = rdv.source === 'ics';
    const confPct = Math.round(Number(rdv.confidence ?? (isIcs ? 0.98 : 0.7)) * 100);
    const needsTimeWarning = !rdv.time_precise && !isIcs;
    const isEditing = this._editingUids.has(rdv.uid);
    const busyAction = this._busyUids.get(rdv.uid);
    const draft = isEditing ? this._getDraft(rdv) : null;

    const whenText = rdv.pretty_when || rdv.dtstart || 'Date à vérifier';
    const senderText = rdv.email_from || rdv.organizer_email || '';
    const recvText = this._formatReceivedAt(rdv.received_at);

    return `
      <div class="rdv-item ${busyAction ? 'is-busy' : ''}">
        <div class="rdv-top">
          <div class="badges">
            <span class="badge ${isIcs ? 'badge-ics' : 'badge-ai'}">
              ${isIcs ? '📅 Invitation .ics' : '✨ Détecté par IA'}
            </span>
            <span class="badge badge-conf" title="Indice de confiance de l'extraction">
              Fiabilité ${confPct}%
            </span>
          </div>
          ${recvText ? `<span class="recv-date">Reçu ${this._escapeHtml(recvText)}</span>` : ''}
        </div>

        <div class="rdv-title">${this._escapeHtml(rdv.title || 'Rendez-vous sans titre')}</div>

        <div class="rdv-when">
          <span class="meta-icon">🕒</span>
          <span>${this._escapeHtml(whenText)}</span>
        </div>

        ${
          needsTimeWarning
            ? `
              <div class="time-warning">
                ⚠️ <strong>Heure non précisée dans l'email.</strong>
                Cliquez sur <em>« Modifier / Horaire »</em> pour indiquer une heure, ou acceptez tel quel pour l'ajouter en journée entière.
              </div>
            `
            : ''
        }

        <div class="rdv-meta-grid">
          ${
            rdv.location
              ? `<div class="meta-row"><span class="meta-label">📍 Lieu :</span> <span>${this._escapeHtml(rdv.location)}</span></div>`
              : ''
          }
          ${
            senderText
              ? `<div class="meta-row"><span class="meta-label">✉️ De :</span> <span>${this._escapeHtml(senderText)}</span></div>`
              : ''
          }
          ${
            rdv.email_subject
              ? `<div class="meta-row"><span class="meta-label">📌 Objet :</span> <span>${this._escapeHtml(rdv.email_subject)}</span></div>`
              : ''
          }
          ${
            rdv.notes
              ? `<div class="meta-row notes-box"><span class="meta-label">💡 Note :</span> <span>${this._escapeHtml(rdv.notes)}</span></div>`
              : ''
          }
        </div>

        ${
          rdv.description
            ? `
              <details class="mail-excerpt">
                <summary>Voir l'extrait de l'email</summary>
                <pre>${this._escapeHtml(rdv.description)}</pre>
              </details>
            `
            : ''
        }

        ${isEditing ? this._renderEditForm(rdv, draft) : ''}

        <div class="rdv-actions">
          <button
            class="btn btn-edit ${isEditing ? 'active' : ''}"
            data-action="toggle-edit"
            data-uid="${this._escapeHtml(rdv.uid)}"
            ${busyAction ? 'disabled' : ''}
          >
            ${isEditing ? 'Fermer l’édition' : '✏️ Modifier / Horaire'}
          </button>

          <div class="decision-btns">
            <button
              class="btn btn-decline"
              data-action="decline"
              data-uid="${this._escapeHtml(rdv.uid)}"
              ${busyAction ? 'disabled' : ''}
            >
              ${busyAction === 'decline' ? 'Refus...' : '✕ Refuser'}
            </button>
            <button
              class="btn btn-accept"
              data-action="accept"
              data-uid="${this._escapeHtml(rdv.uid)}"
              ${busyAction ? 'disabled' : ''}
            >
              ${busyAction === 'accept' ? 'Ajout Agenda...' : '✓ Accepter (Agenda)'}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  _renderEditForm(rdv, draft) {
    const uidAttr = this._escapeHtml(rdv.uid);
    return `
      <div class="edit-panel">
        <div class="edit-grid">
          <label class="field field-full">
            <span>Titre dans Google Agenda</span>
            <input
              type="text"
              data-uid="${uidAttr}"
              data-draft-field="title"
              value="${this._escapeHtml(draft.title)}"
            />
          </label>

          <label class="field">
            <span>Date</span>
            <input
              type="date"
              data-uid="${uidAttr}"
              data-draft-field="date"
              value="${this._escapeHtml(draft.date)}"
            />
          </label>

          <label class="field checkbox-field">
            <input
              type="checkbox"
              data-uid="${uidAttr}"
              data-draft-field="all_day"
              ${draft.all_day ? 'checked' : ''}
            />
            <span>Journée entière</span>
          </label>

          <label class="field ${draft.all_day ? 'field-muted' : ''}">
            <span>Heure de début</span>
            <input
              type="time"
              data-uid="${uidAttr}"
              data-draft-field="start_time"
              value="${this._escapeHtml(draft.start_time)}"
            />
          </label>

          <label class="field ${draft.all_day ? 'field-muted' : ''}">
            <span>Heure de fin</span>
            <input
              type="time"
              data-uid="${uidAttr}"
              data-draft-field="end_time"
              value="${this._escapeHtml(draft.end_time)}"
            />
          </label>

          <label class="field field-full">
            <span>Lieu</span>
            <input
              type="text"
              placeholder="Bureau, Visioconférence, Adresse..."
              data-uid="${uidAttr}"
              data-draft-field="location"
              value="${this._escapeHtml(draft.location)}"
            />
          </label>

          <label class="field field-full">
            <span>Notes (ajoutées à la description Google Agenda)</span>
            <textarea
              rows="2"
              data-uid="${uidAttr}"
              data-draft-field="notes"
            >${this._escapeHtml(draft.notes)}</textarea>
          </label>
        </div>
      </div>
    `;
  }

  _styles() {
    return `
      :host {
        display: block;
      }
      ha-card {
        background: var(--ha-card-background, var(--card-background-color, #fff));
        color: var(--primary-text-color, #212121);
        border-radius: var(--ha-card-border-radius, 12px);
        overflow: hidden;
      }
      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 16px 16px 8px 16px;
        gap: 8px;
      }
      .title-wrap {
        display: flex;
        align-items: center;
        gap: 10px;
      }
      .title {
        font-size: 1.12rem;
        font-weight: 600;
        letter-spacing: -0.01em;
      }
      .count-badge {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 24px;
        height: 24px;
        padding: 0 8px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 700;
        background: var(--secondary-background-color, rgba(127, 127, 127, 0.15));
        color: var(--secondary-text-color, #666);
      }
      .count-badge.has-items {
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .header-actions {
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .sync-time {
        font-size: 0.75rem;
        color: var(--secondary-text-color, #757575);
      }
      .icon-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 32px;
        height: 32px;
        border-radius: 50%;
        border: none;
        background: transparent;
        color: var(--secondary-text-color, #757575);
        cursor: pointer;
        transition: background 0.15s ease, color 0.15s ease;
      }
      .icon-btn:hover {
        background: var(--secondary-background-color, rgba(127, 127, 127, 0.15));
        color: var(--primary-text-color, #212121);
      }
      .icon-btn.spinning svg {
        animation: spin 0.8s linear infinite;
      }
      @keyframes spin {
        to { transform: rotate(360deg); }
      }
      .alert-error {
        margin: 4px 16px 8px 16px;
        padding: 10px 12px;
        border-radius: 8px;
        background: rgba(219, 68, 55, 0.12);
        border: 1px solid rgba(219, 68, 55, 0.4);
        color: var(--error-color, #db4437);
        font-size: 0.85rem;
      }
      .missing-entity {
        padding: 16px;
        color: var(--error-color, #db4437);
        font-size: 0.9rem;
        line-height: 1.5;
      }
      .card-body {
        padding: 8px 16px 16px 16px;
        display: flex;
        flex-direction: column;
        gap: 12px;
      }
      .empty-state {
        text-align: center;
        padding: 20px 12px;
        color: var(--secondary-text-color, #757575);
      }
      .empty-icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 38px;
        height: 38px;
        border-radius: 50%;
        background: rgba(67, 160, 71, 0.14);
        color: var(--success-color, #43a047);
        font-weight: 700;
        font-size: 1.1rem;
        margin-bottom: 8px;
      }
      .empty-title {
        font-weight: 600;
        color: var(--primary-text-color, #212121);
        margin-bottom: 4px;
      }
      .empty-sub {
        font-size: 0.83rem;
      }
      .rdv-item {
        border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.22));
        border-radius: 12px;
        padding: 14px;
        background: var(--secondary-background-color, rgba(127, 127, 127, 0.04));
        display: flex;
        flex-direction: column;
        gap: 10px;
        transition: opacity 0.2s ease;
      }
      .rdv-item.is-busy {
        opacity: 0.65;
        pointer-events: none;
      }
      .rdv-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 6px;
      }
      .badges {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: wrap;
      }
      .badge {
        font-size: 0.73rem;
        font-weight: 600;
        padding: 3px 8px;
        border-radius: 999px;
      }
      .badge-ics {
        background: rgba(3, 169, 244, 0.15);
        color: var(--primary-color, #0288d1);
      }
      .badge-ai {
        background: rgba(156, 39, 176, 0.14);
        color: #ab47bc;
      }
      .badge-conf {
        background: rgba(127, 127, 127, 0.14);
        color: var(--secondary-text-color, #757575);
      }
      .recv-date {
        font-size: 0.74rem;
        color: var(--secondary-text-color, #757575);
      }
      .rdv-title {
        font-size: 1.05rem;
        font-weight: 650;
        line-height: 1.3;
      }
      .rdv-when {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.93rem;
        font-weight: 600;
        color: var(--primary-color, #03a9f4);
      }
      .time-warning {
        font-size: 0.82rem;
        line-height: 1.4;
        padding: 8px 10px;
        border-radius: 8px;
        background: rgba(255, 152, 0, 0.14);
        border-left: 3px solid var(--warning-color, #fb8c00);
        color: var(--primary-text-color, #212121);
      }
      .rdv-meta-grid {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.85rem;
      }
      .meta-row {
        line-height: 1.35;
        word-break: break-word;
      }
      .meta-label {
        font-weight: 600;
        color: var(--secondary-text-color, #757575);
        margin-right: 4px;
      }
      .notes-box {
        margin-top: 2px;
        padding: 7px 10px;
        border-radius: 8px;
        background: var(--ha-card-background, rgba(127, 127, 127, 0.08));
      }
      .mail-excerpt {
        font-size: 0.8rem;
        color: var(--secondary-text-color, #757575);
      }
      .mail-excerpt summary {
        cursor: pointer;
        user-select: none;
        font-weight: 500;
      }
      .mail-excerpt pre {
        margin: 8px 0 0 0;
        padding: 10px;
        border-radius: 8px;
        background: var(--ha-card-background, rgba(0, 0, 0, 0.05));
        white-space: pre-wrap;
        word-break: break-word;
        font-family: inherit;
        font-size: 0.8rem;
        max-height: 180px;
        overflow-y: auto;
        color: var(--primary-text-color, #212121);
      }
      .edit-panel {
        border-top: 1px dashed var(--divider-color, rgba(127, 127, 127, 0.3));
        padding-top: 10px;
      }
      .edit-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 10px;
      }
      .field {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.78rem;
        font-weight: 500;
        color: var(--secondary-text-color, #757575);
      }
      .field-full {
        grid-column: 1 / -1;
      }
      .field-muted {
        opacity: 0.55;
      }
      .checkbox-field {
        flex-direction: row;
        align-items: center;
        gap: 8px;
        align-self: end;
        padding-bottom: 8px;
        font-size: 0.85rem;
        color: var(--primary-text-color, #212121);
        cursor: pointer;
      }
      .field input[type="text"],
      .field input[type="date"],
      .field input[type="time"],
      .field textarea {
        box-sizing: border-box;
        width: 100%;
        padding: 7px 9px;
        border-radius: 8px;
        border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.35));
        background: var(--ha-card-background, #fff);
        color: var(--primary-text-color, #212121);
        font-family: inherit;
        font-size: 0.88rem;
      }
      .rdv-actions {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 2px;
      }
      .decision-btns {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-left: auto;
      }
      .btn {
        border: none;
        border-radius: 8px;
        padding: 8px 12px;
        font-family: inherit;
        font-size: 0.84rem;
        font-weight: 600;
        cursor: pointer;
        transition: filter 0.15s ease, transform 0.05s ease;
      }
      .btn:active {
        transform: scale(0.98);
      }
      .btn:disabled {
        cursor: wait;
      }
      .btn-edit {
        background: transparent;
        border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.35));
        color: var(--primary-text-color, #212121);
      }
      .btn-edit.active {
        border-color: var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
      }
      .btn-decline {
        background: rgba(219, 68, 55, 0.13);
        color: var(--error-color, #db4437);
      }
      .btn-decline:hover {
        filter: brightness(0.95);
      }
      .btn-accept {
        background: var(--success-color, #2e7d32);
        color: #fff;
      }
      .btn-accept:hover {
        filter: brightness(1.06);
      }
      @media (max-width: 480px) {
        .edit-grid {
          grid-template-columns: 1fr;
        }
        .decision-btns {
          width: 100%;
          justify-content: stretch;
        }
        .decision-btns .btn {
          flex: 1;
        }
      }
    `;
  }
}

class N8nRdvCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
    this._hass = null;
  }

  set hass(hass) {
    const prevSensors = findN8nRdvSensors(this._hass)
      .map((s) => s.entity_id)
      .join(',');
    this._hass = hass;
    const nextSensors = findN8nRdvSensors(hass)
      .map((s) => s.entity_id)
      .join(',');
    if (prevSensors !== nextSensors) {
      this._render();
    }
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  _update(field, value) {
    const next = { ...this._config };
    if (value === '' && field === 'entity') {
      delete next.entity;
    } else {
      next[field] = value;
    }
    this._config = next;
    this.dispatchEvent(
      new CustomEvent('config-changed', {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      })
    );
  }

  _escape(val) {
    return String(val ?? '').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  }

  _render() {
    if (!this.shadowRoot) return;
    const title = this._config.title ?? 'Rendez-vous détectés';
    const entity = this._config.entity ?? '';
    const showEmpty = this._config.show_empty !== false;
    const sensors = findN8nRdvSensors(this._hass);

    const optionsHtml = [
      `<option value="" ${!entity ? 'selected' : ''}>Détection automatique (${
        sensors[0] ? this._escape(sensors[0].name) : 'première instance n8n_rdv'
      })</option>`,
      ...sensors.map(
        (s) =>
          `<option value="${this._escape(s.entity_id)}" ${
            entity === s.entity_id ? 'selected' : ''
          }>${this._escape(s.name)} (${this._escape(s.entity_id)})</option>`
      ),
    ].join('');

    this.shadowRoot.innerHTML = `
      <style>
        .editor { display: flex; flex-direction: column; gap: 14px; padding: 8px 0; }
        label { display: flex; flex-direction: column; gap: 5px; font-size: 0.85rem; }
        input[type="text"], select {
          padding: 8px 10px;
          border-radius: 6px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color, #212121);
          font-family: inherit;
          font-size: 0.9rem;
        }
        .hint { font-size: 0.76rem; color: var(--secondary-text-color, #757575); }
        .row { flex-direction: row; align-items: center; gap: 8px; cursor: pointer; }
      </style>
      <div class="editor">
        <label>
          <span>Titre de la carte</span>
          <input id="title" type="text" value="${this._escape(title)}" />
        </label>
        <label>
          <span>Capteur de l'intégration n8n Rendez-vous</span>
          <select id="entity_select">${optionsHtml}</select>
          <span class="hint">La communication avec n8n passe automatiquement par l'intégration côté serveur.</span>
        </label>
        <label class="row">
          <input id="show_empty" type="checkbox" ${showEmpty ? 'checked' : ''} />
          <span>Afficher la carte même lorsqu'il n'y a aucun RDV en attente</span>
        </label>
      </div>
    `;

    this.shadowRoot.getElementById('title').addEventListener('input', (e) =>
      this._update('title', e.target.value)
    );
    this.shadowRoot.getElementById('entity_select').addEventListener('change', (e) =>
      this._update('entity', e.target.value)
    );
    this.shadowRoot.getElementById('show_empty').addEventListener('change', (e) =>
      this._update('show_empty', e.target.checked)
    );
  }
}

function registerCard() {
  if (typeof customElements === 'undefined') return;
  if (!customElements.get('n8n-rdv-card')) {
    try {
      customElements.define('n8n-rdv-card', N8nRdvCard);
      console.info(
        `%c N8N-RDV-CARD %c v${CARD_VERSION} `,
        'background:#03a9f4;color:#fff;font-weight:700;padding:2px 6px;border-radius:4px 0 0 4px;',
        'background:#263238;color:#fff;font-weight:600;padding:2px 6px;border-radius:0 4px 4px 0;'
      );
    } catch (_e) {}
  }
  if (!customElements.get('n8n-rdv-card-editor')) {
    try {
      customElements.define('n8n-rdv-card-editor', N8nRdvCardEditor);
    } catch (_e) {}
  }
}

// Initial registration
registerCard();

// Re-register if scoped custom element registry or core components load later
if (typeof customElements !== 'undefined' && customElements.whenDefined) {
  customElements.whenDefined('ha-card').then(registerCard).catch(() => {});
  customElements.whenDefined('hui-view').then(registerCard).catch(() => {});
}
if (typeof window !== 'undefined') {
  window.addEventListener('DOMContentLoaded', registerCard);
}

window.customCards = window.customCards || [];
const cardEntry = {
  type: 'n8n-rdv-card',
  name: 'Rendez-vous n8n',
  description:
    'Affiche et valide les rendez-vous détectés par n8n via l’intégration serveur sécurisée n8n_rdv.',
  preview: false,
};
const existingIdx = window.customCards.findIndex((c) => c.type === 'n8n-rdv-card');
if (existingIdx >= 0) {
  window.customCards[existingIdx] = cardEntry;
} else {
  window.customCards.push(cardEntry);
}
