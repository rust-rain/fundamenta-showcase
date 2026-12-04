function fundamentaApp() {
  const screenerColumns = [
    {key: 'company', label: 'Company', kind: 'company'},
    {key: 'debt_to_fcf', label: 'Debt / FCF (FY)', kind: 'multiple', metric: 'debt_to_fcf', field: 'value'},
    {key: 'fcf_margin', label: 'FCF margin (FY)', kind: 'growth', metric: 'fcf_margin_pct', field: 'value'},
    {key: 'revenue_growth', label: 'Revenue growth (FY YoY)', kind: 'growth', metric: 'revenue', field: 'fy1_yoy_growth'},
    {key: 'revenue_ttm_growth', label: 'Revenue growth (TTM YoY)', kind: 'growth', metric: 'revenue', field: 'ttm_yoy_growth'},
    {key: 'net_income_growth', label: 'Net income (FY YoY)', kind: 'growth', metric: 'net_income', field: 'fy1_yoy_growth'},
    {key: 'free_cash_flow', label: 'Free cash flow (USD)', kind: 'money', metric: 'free_cash_flow', field: 'value_usd'},
    {key: 'capex', label: 'Capex (USD)', kind: 'money', metric: 'capex', field: 'value_usd'},
    {key: 'total_debt', label: 'Total debt (USD)', kind: 'money', metric: 'total_debt', field: 'value_usd'},
    {key: 'revenue_ttm_delta', label: 'Revenue TTM YoY less FY YoY (pp)', kind: 'points', metric: 'revenue', field: 'ttm_growth_minus_fy1_growth'},
  ];
  const displayTime = new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'medium', timeStyle: 'long', timeZone: 'Europe/Berlin',
  });
  const decimal = new Intl.NumberFormat('en-GB', {maximumFractionDigits: 2});
  const money = new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', notation: 'compact', maximumFractionDigits: 2,
  });

  async function request(url, body) {
    const response = await fetch(url, body === undefined ? undefined : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Request failed');
    return data;
  }

  return {
    activePage: 'overview',
    demo: new URLSearchParams(location.search).get('demo') === '1',
    fund: '',
    notice: '',
    overview: {columns: [], rows: [], total: 0, funds: [], refresh: {}},
    overviewSort: {key: 'ticker', direction: 'asc'},
    savedFilters: [],
    rows: [],
    total: 0,
    matched: 0,
    saveName: '',
    root: {type: 'group', operator: 'AND', children: []},
    screenSort: {key: 'revenue_growth', direction: 'desc'},
    screenerColumns,
    filterableColumns: screenerColumns.filter(column => column.metric),
    viewVersion: 0,
    requestVersion: 0,
    timer: null,
    presets: [
      {label: 'Debt / FCF', unit: '×', columnKey: 'debt_to_fcf', op: '<', value: 5},
      {label: 'FCF margin', unit: '%', columnKey: 'fcf_margin', op: '>', value: 10},
      {label: 'Revenue growth (FY YoY)', unit: '%', columnKey: 'revenue_growth', op: '>', value: 10},
    ],

    async init() {
      await Promise.all([this.loadSavedFilters(), this.loadMode()]);
    },

    async loadMode() {
      this.viewVersion++;
      clearTimeout(this.timer);
      this.notice = '';
      this.rows = [];
      this.total = 0;
      this.matched = 0;
      this.overview = {columns: [], rows: [], total: 0, funds: [], refresh: {}};
      try {
        await this.loadOverview();
        if (!this.demo && !this.overview.refresh.running) await this.refresh(false);
        else this.schedulePoll();
        if (this.activePage === 'screener') await this.runScreen();
      } catch (error) {
        this.notice = error.message;
      }
    },

    toggleMode() {
      this.demo = !this.demo;
      this.fund = '';
      const url = new URL(location.href);
      if (this.demo) url.searchParams.set('demo', '1');
      else url.searchParams.delete('demo');
      history.replaceState(null, '', url);
      this.loadMode();
    },

    selectPage(page) {
      this.activePage = page;
      if (page === 'screener') this.runScreen();
    },

    async loadOverview() {
      const current = this.viewVersion;
      const data = await request(this.demo ? '/api/overview?demo=true' : '/api/overview');
      if (current === this.viewVersion) this.overview = data;
    },

    async refresh(force = true) {
      const current = this.viewVersion;
      try {
        this.notice = '';
        const data = await request('/api/refresh', {force});
        if (current !== this.viewVersion) return;
        this.overview.refresh = data;
        if (force && !data.accepted && !data.running) this.notice = 'Refresh available shortly.';
        await this.loadOverview();
        this.schedulePoll();
      } catch (error) {
        if (current === this.viewVersion) this.notice = error.message;
      }
    },

    schedulePoll() {
      clearTimeout(this.timer);
      if (this.demo || !this.overview.refresh.running) return;
      const current = this.viewVersion;
      this.timer = setTimeout(async () => {
        if (current !== this.viewVersion) return;
        try {
          await this.loadOverview();
          if (current !== this.viewVersion) return;
          this.schedulePoll();
          if (!this.overview.refresh.running && this.activePage === 'screener') await this.runScreen();
        } catch (error) {
          this.notice = error.message;
        }
      }, 1200);
    },

    refreshText() {
      const refresh = this.overview.refresh;
      if (refresh.running) return 'Refreshing · ' + refresh.done + ' of ' + refresh.total + ' checked';
      if (refresh.error) return refresh.error;
      if (!refresh.completed_at) return 'Waiting for first refresh';
      return 'Last refresh · ' + refresh.loaded + ' loaded · ' + refresh.failed + ' failed · ' + refresh.partial + ' partial';
    },

    coverageText(fund) {
      if (fund.coverage === 'unavailable') return 'Holdings unavailable';
      if (fund.coverage === 'complete') return 'Complete · ' + fund.equity_count + ' equities';
      return 'Partial · ' + fund.equity_count + ' of ' + (fund.known_total ?? 'unknown') + ' equities';
    },

    async exportRaw() {
      try {
        const data = await request('/api/raw/export', {demo: this.demo});
        this.notice = 'Exported ' + data.rows_exported + ' rows to ' + data.files.csv;
      } catch (error) {
        this.notice = error.message;
      }
    },

    async loadSavedFilters() {
      try {
        this.savedFilters = await request('/api/saved-filters');
      } catch (error) {
        this.notice = error.message;
      }
    },

    async runScreen() {
      const payload = {
        filter: this.root.children.length ? this.clean(this.root) : null,
        demo: this.demo, fund: this.fund || null,
      };
      const current = ++this.requestVersion;
      const view = this.viewVersion;
      try {
        const data = await request('/api/screen', payload);
        if (current !== this.requestVersion || view !== this.viewVersion) return;
        this.rows = data.rows;
        this.total = data.total;
        this.matched = data.matched;
        this.notice = '';
      } catch (error) {
        if (current === this.requestVersion && view === this.viewVersion) this.notice = error.message;
      }
    },

    setOverviewSort(key) {
      this.overviewSort = this.nextSort(this.overviewSort, key, ['ticker', 'company_name'].includes(key) ? 'asc' : 'desc');
    },

    setScreenSort(key) {
      this.screenSort = this.nextSort(this.screenSort, key, key === 'company' ? 'asc' : 'desc');
    },

    nextSort(sort, key, defaultDirection) {
      return sort.key === key
        ? {key, direction: sort.direction === 'asc' ? 'desc' : 'asc'}
        : {key, direction: defaultDirection};
    },

    sortIndicator(sort, key) {
      if (sort.key !== key) return '';
      return sort.direction === 'asc' ? '↑' : '↓';
    },

    ariaSort(sort, key) {
      if (sort.key !== key) return 'none';
      return sort.direction === 'asc' ? 'ascending' : 'descending';
    },

    sortedOverviewRows() {
      return this.overview.rows.filter(row => !this.fund || row.memberships.some(item => item.fund === this.fund))
        .sort((a, b) => this.compare(a[this.overviewSort.key], b[this.overviewSort.key], this.overviewSort.direction));
    },

    sortedScreenRows() {
      const column = this.screenerColumns.find(item => item.key === this.screenSort.key);
      const value = row => column.kind === 'company' ? row.ticker : this.getMetricCell(row, column);
      return [...this.rows].sort((a, b) => this.compare(value(a), value(b), this.screenSort.direction));
    },

    compare(a, b, direction) {
      const missing = value => value == null || value === '';
      if (missing(a)) return missing(b) ? 0 : 1;
      if (missing(b)) return -1;
      const result = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b));
      return direction === 'asc' ? result : -result;
    },

    getMetricCell(row, column) {
      return row.metrics?.[column.metric]?.[column.field] ?? null;
    },

    newCriterion(overrides = {}) {
      const criterion = {id: crypto.randomUUID(), type: 'criterion', columnKey: 'revenue_growth',
        op: '>', value: 10, ...overrides};
      this.syncCriterion(criterion, false);
      return criterion;
    },

    newGroup() {
      return {id: crypto.randomUUID(), type: 'group', operator: 'OR', children: [this.newCriterion()]};
    },

    validValue(value) {
      return value !== '' && value != null && Number.isFinite(Number(value));
    },

    addPreset(preset) {
      if (!this.validValue(preset.value)) return;
      const {columnKey, op, value} = preset;
      this.root.children.push(this.newCriterion({columnKey, op, value: Number(value)}));
      this.runScreen();
    },

    addCriterion(operator) {
      this.root.operator = operator;
      this.root.children.push(this.newCriterion());
      this.runScreen();
    },

    clearFilters() {
      this.root = {type: 'group', operator: 'AND', children: []};
      this.runScreen();
    },

    syncCriterion(criterion, shouldRun = true) {
      const column = this.filterableColumns.find(item => item.key === criterion.columnKey);
      criterion.metric = column.metric;
      criterion.field = column.field;
      if (shouldRun) this.runScreen();
    },

    clean(node) {
      if (node.type === 'group') return {type: 'group', operator: node.operator, children: node.children.map(child => this.clean(child))};
      return {type: 'criterion', metric: node.metric, field: node.field, op: node.op, value: node.value};
    },

    loadFilter(filter) {
      this.root = this.withIds(filter.filter);
      this.selectPage('screener');
    },

    withIds(node) {
      const copy = {...node, id: crypto.randomUUID()};
      if (copy.children) copy.children = copy.children.map(child => this.withIds(child));
      if (copy.metric && copy.field) {
        const column = this.filterableColumns.find(item => item.metric === copy.metric && item.field === copy.field);
        copy.columnKey = column?.key ?? '';
      }
      return copy;
    },

    async saveFilter() {
      if (!this.saveName.trim()) return;
      try {
        await request('/api/saved-filters', {name: this.saveName, filter: this.clean(this.root)});
        this.saveName = '';
        await this.loadSavedFilters();
      } catch (error) {
        this.notice = error.message;
      }
    },

    dateTime(value) {
      if (!value) return '—';
      const date = new Date(value);
      const offset = new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Europe/Berlin', timeZoneName: 'shortOffset',
      }).formatToParts(date).find(part => part.type === 'timeZoneName')?.value;
      const zone = offset === 'GMT+2' ? 'CEST' : 'CET';
      return displayTime.format(date).replace(/(?:GMT[+\-]\d+(?::\d+)?|CEST|CET)$/, zone);
    },

    cell(kind, value) {
      if (value === '' || value == null) return '—';
      if (kind === 'growth') return decimal.format(value) + '%';
      if (kind === 'multiple') return decimal.format(value) + '×';
      if (kind === 'points') return decimal.format(value) + ' pp';
      if (kind === 'money') return money.format(value);
      if (kind === 'datetime') return this.dateTime(value);
      return String(value);
    },

    growthBadgeClass(value) {
      const base = 'inline-flex min-w-16 justify-center rounded-full px-2.5 py-1 text-xs font-bold ring-1 ';
      if (value == null) return base + 'bg-slate-800 text-slate-300 ring-slate-700';
      if (value < 0) return base + 'bg-red-500/15 text-red-200 ring-red-400/30';
      if (value > 20) return base + 'bg-fuchsia-500/20 text-fuchsia-200 ring-fuchsia-400/40';
      if (value >= 15) return base + 'bg-emerald-500/15 text-emerald-200 ring-emerald-400/30';
      if (value >= 5) return base + 'bg-orange-500/15 text-orange-200 ring-orange-400/30';
      return base + 'bg-slate-700/70 text-slate-200 ring-slate-600';
    },

    navClass(active) {
      return active ? 'rounded-lg bg-cyan-400 px-3 py-2 text-sm font-bold text-slate-950'
        : 'rounded-lg border border-slate-700 px-3 py-2 text-sm font-semibold text-slate-200 hover:bg-slate-800';
    },

    logicButtonClass(active) {
      return this.navClass(active);
    },

    warningText(row) {
      return row.overview_warnings || '—';
    },
  };
}
