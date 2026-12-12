/*!
 * Company Dairy / WorkSense AI — Public Integration API client
 * Version 1.0 · MIT License
 *
 * A dependency-free browser/Node client for the read-only WorkSense agent that
 * runs on http://127.0.0.1:8765.
 *
 *   const client = new CompanyDairyClient({ baseUrl: 'http://127.0.0.1:8765' });
 *   await client.health();
 *
 * The agent must allow the calling browser origin (Settings → Public Integration
 * API) and, when an API key is configured, the client must be given that key.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.CompanyDairy = factory();
    root.CompanyDairyClient = root.CompanyDairy.CompanyDairyClient;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var VERSION = '1.0';
  var DEFAULT_BASE_URL = 'http://127.0.0.1:8765';
  var API_PREFIX = '/api/v1/public';

  function normaliseBaseUrl(value) {
    var base = String(value || DEFAULT_BASE_URL).trim();
    if (!base) base = DEFAULT_BASE_URL;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(base)) base = 'http://' + base;
    return base.replace(/\/+$/, '');
  }

  function buildQuery(params) {
    if (!params) return '';
    var parts = [];
    Object.keys(params).forEach(function (key) {
      var value = params[key];
      if (value === undefined || value === null || value === '') return;
      if (Array.isArray(value)) {
        value.forEach(function (item) {
          if (item !== undefined && item !== null && item !== '') {
            parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(String(item)));
          }
        });
        return;
      }
      parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(String(value)));
    });
    return parts.length ? '?' + parts.join('&') : '';
  }

  function ClientError(message, status, payload) {
    var error = new Error(message);
    error.name = 'CompanyDairyError';
    error.status = status || 0;
    error.payload = payload || null;
    return error;
  }

  /**
   * @param {object} [options]
   * @param {string} [options.baseUrl] Agent URL. Defaults to http://127.0.0.1:8765
   * @param {string} [options.apiKey] Optional key sent as X-API-Key
   * @param {Function} [options.fetch] Custom fetch implementation (tests/Node)
   * @param {number} [options.timeoutMs] Abort a request after this many ms
   */
  function CompanyDairyClient(options) {
    options = options || {};
    this.baseUrl = normaliseBaseUrl(options.baseUrl);
    this.apiKey = options.apiKey ? String(options.apiKey) : '';
    this.fetchImpl = options.fetch || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
    this.timeoutMs = Number(options.timeoutMs || 15000);
    if (!this.fetchImpl) {
      throw new Error('No fetch implementation available. Pass options.fetch in this environment.');
    }
  }

  CompanyDairyClient.VERSION = VERSION;
  CompanyDairyClient.API_PREFIX = API_PREFIX;
  CompanyDairyClient.DEFAULT_BASE_URL = DEFAULT_BASE_URL;

  CompanyDairyClient.prototype.setApiKey = function (key) {
    this.apiKey = key ? String(key) : '';
    return this;
  };

  CompanyDairyClient.prototype.setBaseUrl = function (baseUrl) {
    this.baseUrl = normaliseBaseUrl(baseUrl);
    return this;
  };

  CompanyDairyClient.prototype._url = function (path, params) {
    var suffix = path.charAt(0) === '/' ? path : '/' + path;
    return this.baseUrl + API_PREFIX + suffix + buildQuery(params);
  };

  CompanyDairyClient.prototype._request = async function (path, params) {
    var url = this._url(path, params);
    var headers = { Accept: 'application/json' };
    if (this.apiKey) headers['X-API-Key'] = this.apiKey;

    var controller = null;
    var timer = null;
    var init = { method: 'GET', headers: headers, mode: 'cors', credentials: 'omit' };
    if (this.timeoutMs > 0 && typeof AbortController === 'function') {
      controller = new AbortController();
      init.signal = controller.signal;
      timer = setTimeout(function () { controller.abort(); }, this.timeoutMs);
    }

    var response;
    try {
      response = await this.fetchImpl(url, init);
    } catch (cause) {
      var reason = cause && cause.name === 'AbortError'
        ? 'Request timed out after ' + this.timeoutMs + ' ms'
        : 'Cannot reach the WorkSense agent at ' + this.baseUrl
          + '. Is it running, and is this origin allowed?';
      throw ClientError(reason, 0, cause);
    } finally {
      if (timer) clearTimeout(timer);
    }

    var text = await response.text();
    var payload = null;
    if (text) {
      try { payload = JSON.parse(text); } catch (_) { payload = text; }
    }

    if (!response.ok) {
      var detail = payload && (payload.detail || payload.error);
      throw ClientError(
        detail || ('Request failed with HTTP ' + response.status),
        response.status,
        payload
      );
    }
    return payload;
  };

  /** Liveness, version and capability probe. Safe to call without a key. */
  CompanyDairyClient.prototype.health = function () {
    return this._request('/health');
  };

  /**
   * @param {object} [params]
   * @param {string} [params.workspace=company]
   * @param {string} [params.period=daily]
   * @param {string} [params.date] YYYY-MM-DD
   * @param {string} [params.start]
   * @param {string} [params.end]
   * @param {number} [params.days]
   * @param {boolean} [params.includePersonal]
   */
  CompanyDairyClient.prototype.dailySummary = function (params) {
    params = params || {};
    return this._request('/daily-summary', {
      workspace: params.workspace,
      period: params.period,
      date: params.date,
      start: params.start,
      end: params.end,
      days: params.days,
      include_personal: params.includePersonal ? 'true' : undefined,
    });
  };

  /**
   * @param {object} [params]
   * @param {string} [params.q]
   * @param {number} [params.limit=20]
   * @param {number} [params.days=7]
   * @param {string} [params.workspace]
   * @param {boolean} [params.includePersonal]
   */
  CompanyDairyClient.prototype.recall = function (params) {
    params = params || {};
    return this._request('/recall', {
      q: params.q,
      limit: params.limit,
      days: params.days,
      workspace: params.workspace,
      include_personal: params.includePersonal ? 'true' : undefined,
    });
  };

  /**
   * @param {object} [params]
   * @param {number} [params.limit=12]
   * @param {number} [params.days=7]
   * @param {string} [params.workspace]
   * @param {boolean} [params.includePersonal]
   */
  CompanyDairyClient.prototype.screenshots = function (params) {
    params = params || {};
    return this._request('/screenshots', {
      limit: params.limit,
      days: params.days,
      workspace: params.workspace,
      include_personal: params.includePersonal ? 'true' : undefined,
    });
  };

  /**
   * @param {object} [params]
   * @param {string} [params.workspace]
   * @param {string} [params.period=daily]
   * @param {string} [params.date]
   * @param {string} [params.start]
   * @param {string} [params.end]
   * @param {number} [params.days]
   * @param {boolean} [params.includePersonal]
   */
  CompanyDairyClient.prototype.report = function (params) {
    params = params || {};
    return this._request('/report', {
      workspace: params.workspace,
      period: params.period,
      date: params.date,
      start: params.start,
      end: params.end,
      days: params.days,
      include_personal: params.includePersonal ? 'true' : undefined,
    });
  };

  CompanyDairyClient.prototype.thumbnailUrl = function (frameId, options) {
    options = options || {};
    return this._url('/screenshots/' + encodeURIComponent(frameId) + '/thumbnail', {
      workspace: options.workspace,
      include_personal: options.includePersonal ? 'true' : undefined,
      api_key: this.apiKey || undefined,
    });
  };

  CompanyDairyClient.prototype.imageUrl = function (frameId, options) {
    options = options || {};
    return this._url('/screenshots/' + encodeURIComponent(frameId) + '/image', {
      workspace: options.workspace,
      include_personal: options.includePersonal ? 'true' : undefined,
      api_key: this.apiKey || undefined,
    });
  };

  CompanyDairyClient.prototype.docsUrl = function () {
    return this.baseUrl + API_PREFIX + '/docs';
  };

  CompanyDairyClient.prototype.openApiUrl = function () {
    return this.baseUrl + API_PREFIX + '/openapi.json';
  };

  return {
    VERSION: VERSION,
    API_PREFIX: API_PREFIX,
    DEFAULT_BASE_URL: DEFAULT_BASE_URL,
    CompanyDairyClient: CompanyDairyClient,
    createClient: function (options) { return new CompanyDairyClient(options); },
  };
});
