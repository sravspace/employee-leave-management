(() => {
    'use strict';

    const API_ROOT = '/api';
    const THEME_KEY = 'leavewise-theme';
    const TOKEN_KEYS = {
        access: 'leavewise-access-token',
        refresh: 'leavewise-refresh-token',
    };
    const themes = ['aurora-black', 'midnight-blue', 'aurora-light'];
    const roleLabels = {
        employee: 'Employee workspace',
        manager: 'Manager workspace',
        admin: 'Admin workspace',
    };
    const navigationByRole = {
        employee: [
            { label: 'Overview', icon: '⌂', page: 'overview' },
            { label: 'My leave', icon: '◷', page: 'leave' },
            { label: 'Balances', icon: '◈', page: 'balances' },
        ],
        manager: [
            { label: 'Overview', icon: '⌂', page: 'overview' },
            { label: 'Team requests', icon: '◷', page: 'team' },
            { label: 'Cancellations', icon: '↶', page: 'cancellations' },
            { label: 'My leave', icon: '◷', page: 'my-leave' },
            { label: 'My balances', icon: '◈', page: 'my-balances' },
        ],
        admin: [
            { label: 'Overview', icon: '⌂', page: 'overview' },
            { label: 'Employees', icon: '♙', page: 'employees' },
            { label: 'Leave setup', icon: '⚙', page: 'leave-setup' },
            { label: 'Balances', icon: '◈', page: 'balances' },
            { label: 'Requests', icon: '◷', page: 'requests' },
            { label: 'Audit', icon: '≡', page: 'audit' },
        ],
    };

    const elements = {};
    let activeRole = null;
    let activeProfile = null;
    let refreshPromise = null;
    let activeLeaveTypes = new Map();
    let pendingWorkflowAction = null;
    let pendingAdminAction = null;
    let adminData = {};
    const panelStates = new WeakMap();

    class ApiError extends Error {
        constructor(status, data) {
            super(messageFromResponse(data) || `Request failed (${status}).`);
            this.name = 'ApiError';
            this.status = status;
            this.data = data;
        }
    }

    function messageFromResponse(data) {
        if (!data) return '';
        if (typeof data === 'string') return data;
        if (typeof data.detail === 'string') return data.detail;
        for (const [field, value] of Object.entries(data)) {
            const message = Array.isArray(value) ? value[0] : value;
            if (typeof message === 'string') {
                return field === 'non_field_errors' ? message : `${field}: ${message}`;
            }
        }
        return '';
    }

    async function readResponse(response) {
        const text = await response.text();
        if (!text) return null;
        try {
            return JSON.parse(text);
        } catch {
            return text;
        }
    }

    async function refreshAccessToken() {
        if (refreshPromise) return refreshPromise;
        const refresh = sessionStorage.getItem(TOKEN_KEYS.refresh);
        if (!refresh) return false;

        refreshPromise = (async () => {
            try {
                const response = await fetch(`${API_ROOT}/auth/refresh/`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ refresh }),
                });
                const data = await readResponse(response);
                if (!response.ok || !data || !data.access) {
                    clearTokens();
                    return false;
                }
                sessionStorage.setItem(TOKEN_KEYS.access, data.access);
                if (data.refresh) {
                    sessionStorage.setItem(TOKEN_KEYS.refresh, data.refresh);
                }
                return true;
            } catch {
                clearTokens();
                return false;
            } finally {
                refreshPromise = null;
            }
        })();
        return refreshPromise;
    }

    async function apiRequest(path, options = {}) {
        const requestOptions = { ...options };
        const headers = new Headers(requestOptions.headers || {});
        const access = sessionStorage.getItem(TOKEN_KEYS.access);
        if (access) headers.set('Authorization', `Bearer ${access}`);
        if (requestOptions.body && !(requestOptions.body instanceof FormData)) {
            headers.set('Content-Type', 'application/json');
        }
        requestOptions.headers = headers;

        let response = await fetch(`${API_ROOT}${path}`, requestOptions);
        if (response.status === 401 && await refreshAccessToken()) {
            const nextAccess = sessionStorage.getItem(TOKEN_KEYS.access);
            headers.set('Authorization', `Bearer ${nextAccess}`);
            response = await fetch(`${API_ROOT}${path}`, requestOptions);
        }
        const data = await readResponse(response);
        if (!response.ok) throw new ApiError(response.status, data);
        return data;
    }

    function clearTokens() {
        sessionStorage.removeItem(TOKEN_KEYS.access);
        sessionStorage.removeItem(TOKEN_KEYS.refresh);
    }

    function setTheme(theme, persist = true) {
        const selected = themes.includes(theme) ? theme : 'midnight-blue';
        document.documentElement.dataset.theme = selected;
        if (elements.themeSelect) elements.themeSelect.value = selected;
        if (persist) {
            try {
                localStorage.setItem(THEME_KEY, selected);
            } catch {
                showToast('Theme preference could not be saved in this browser.', 'error');
            }
        }
    }

    function showToast(message, type = 'info') {
        if (!elements.toastRegion || !message) return;
        const toast = document.createElement('div');
        toast.className = `toast${type === 'error' ? ' toast-error' : ''}${type === 'success' ? ' toast-success' : ''}`;
        toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
        toast.textContent = message;
        elements.toastRegion.append(toast);
        window.setTimeout(() => toast.remove(), 4800);
    }

    function setLoginError(message) {
        elements.loginError.textContent = message;
        elements.loginError.hidden = !message;
    }

    function setLoginBusy(isBusy) {
        elements.loginSubmit.disabled = isBusy;
        elements.loginSubmit.querySelector('span').textContent = isBusy ? 'Signing in…' : 'Sign in';
    }

    async function fetchAllPages(path) {
        const results = [];
        const visited = new Set();
        let nextPath = path;

        while (nextPath) {
            if (visited.has(nextPath)) {
                throw new Error('The API returned a repeated pagination link.');
            }
            visited.add(nextPath);

            const page = await apiRequest(nextPath);
            if (Array.isArray(page)) {
                results.push(...page);
                break;
            }
            if (!page || !Array.isArray(page.results)) {
                throw new Error('The API response did not contain a result list.');
            }
            results.push(...page.results);
            if (!page.next) break;

            const nextUrl = new URL(page.next, window.location.origin);
            if (
                nextUrl.origin !== window.location.origin
                || !nextUrl.pathname.startsWith(`${API_ROOT}/`)
            ) {
                throw new Error('The API returned a pagination link outside this application.');
            }
            nextPath = `${nextUrl.pathname.slice(API_ROOT.length)}${nextUrl.search}`;
        }

        return results;
    }

    function numberValue(value) {
        const number = Number(value);
        return Number.isFinite(number) ? number : 0;
    }

    function formatNumber(value) {
        return new Intl.NumberFormat().format(numberValue(value));
    }

    function formatDate(value) {
        if (!value) return '—';
        const date = new Date(`${value}T00:00:00`);
        if (Number.isNaN(date.getTime())) return String(value);
        return new Intl.DateTimeFormat(undefined, {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
        }).format(date);
    }

    function formatDateRange(request) {
        const start = formatDate(request.start_date);
        const end = formatDate(request.end_date);
        return start === end ? start : `${start} – ${end}`;
    }

    function statusText(status) {
        return {
            P: 'Pending',
            A: 'Approved',
            R: 'Rejected',
            C: 'Cancelled',
        }[status] || 'Unknown';
    }

    function countStatus(records, status) {
        return records.filter((record) => record.status === status).length;
    }

    function createElement(tag, className, text) {
        const element = document.createElement(tag);
        if (className) element.className = className;
        if (text !== undefined && text !== null) element.textContent = String(text);
        return element;
    }

    function renderStatCards(stats) {
        elements.dashboardStats.replaceChildren();
        for (const stat of stats) {
            const card = createElement('article', 'stat-card');
            const top = createElement('div', 'stat-card-top');
            top.append(
                createElement('span', 'stat-label', stat.label),
                createElement('span', 'stat-icon', stat.icon),
            );
            card.append(
                top,
                createElement('strong', 'stat-value', stat.value),
                createElement('span', 'stat-caption', stat.caption),
            );
            elements.dashboardStats.append(card);
        }
    }

    function renderStatusBadge(status) {
        const classNames = {
            P: 'status-pending',
            A: 'status-approved',
            R: 'status-rejected',
            C: 'status-cancelled',
        };
        return createElement(
            'span',
            `status-badge ${classNames[status] || 'status-unknown'}`,
            statusText(status),
        );
    }

    function renderCell(value, kind) {
        if (kind === 'status') return renderStatusBadge(value);
        if (kind === 'actions') {
            const actions = createElement('div', 'table-actions');
            for (const action of value || []) {
                const button = createElement(
                    'button',
                    action.adminAction
                        ? 'table-action'
                        : `table-action${action.variant ? ` table-action-${action.variant}` : ''}`,
                    action.label,
                );
                button.type = 'button';
                button.dataset.recordId = action.id;
                if (action.ariaLabel) button.setAttribute('aria-label', action.ariaLabel);
                if (action.adminAction) {
                    button.dataset.adminAction = action.name;
                    button.dataset.entity = action.entity;
                } else {
                    button.dataset.action = action.name;
                }
                actions.append(button);
            }
            return actions;
        }
        if (value && typeof value === 'object') {
            const content = createElement('div');
            if (value.primary) content.append(createElement('span', 'table-primary', value.primary));
            if (value.secondary) content.append(createElement('span', 'table-secondary', value.secondary));
            return content;
        }
        return document.createTextNode(
            value === undefined || value === null || value === '' ? '—' : String(value),
        );
    }

    function getRowSearchText(row) {
        return Object.entries(row)
            .filter(([key]) => key !== 'actions')
            .map(([, value]) => {
                if (value && typeof value === 'object') {
                    return Object.values(value).join(' ');
                }
                return value === undefined || value === null ? '' : String(value);
            })
            .join(' ')
            .toLocaleLowerCase();
    }

    function updatePanel(panel) {
        const state = panelStates.get(panel);
        if (!state) return;
        const search = state.search.toLocaleLowerCase();
        const filteredRows = state.rows.filter((row) => {
            const matchesSearch = !search || getRowSearchText(row).includes(search);
            const matchesStatus = !state.status || row.status === state.status;
            return matchesSearch && matchesStatus;
        });
        const pageCount = Math.max(1, Math.ceil(filteredRows.length / state.pageSize));
        state.currentPage = Math.min(state.currentPage, pageCount);
        const start = (state.currentPage - 1) * state.pageSize;
        const visibleRows = filteredRows.slice(start, start + state.pageSize);

        state.count.textContent = formatNumber(filteredRows.length);
        state.empty.hidden = visibleRows.length > 0;
        state.tableWrap.hidden = visibleRows.length === 0;
        if (!visibleRows.length) {
            const isFiltered = Boolean(state.search || state.status);
            state.empty.querySelector('strong').textContent = isFiltered
                ? 'No matching results'
                : 'Nothing to show yet';
            state.empty.querySelector('span:last-child').textContent = isFiltered
                ? 'Try adjusting your search or status filter.'
                : state.emptyMessage;
        }

        state.body.replaceChildren();
        for (const row of visibleRows) {
            const tableRow = document.createElement('tr');
            for (const column of state.columns) {
                const cell = document.createElement('td');
                cell.append(renderCell(row[column.key], column.kind));
                tableRow.append(cell);
            }
            state.body.append(tableRow);
        }

        state.pagination.hidden = filteredRows.length <= state.pageSize;
        state.paginationSummary.textContent = filteredRows.length
            ? `Showing ${formatNumber(start + 1)}–${formatNumber(Math.min(start + state.pageSize, filteredRows.length))} of ${formatNumber(filteredRows.length)}`
            : 'No results';
        state.previous.disabled = state.currentPage <= 1;
        state.next.disabled = state.currentPage >= pageCount;
        state.pageLabel.textContent = `Page ${state.currentPage} of ${pageCount}`;
    }

    function renderPanel({
        id,
        page,
        title,
        description,
        columns,
        rows,
        emptyMessage,
        wide = false,
        filterable = false,
        headerActions = [],
    }) {
        const panel = createElement(
            'section',
            `dashboard-panel${wide ? ' dashboard-panel-wide' : ''}`,
        );
        if (id) panel.id = id;
        if (page) panel.dataset.dashboardPage = page;
        panel.setAttribute('aria-labelledby', `${id || page}-heading`);

        const heading = createElement('div', 'panel-heading');
        const headingCopy = createElement('div');
        headingCopy.append(
            createElement('h2', '', title),
            createElement('p', '', description),
        );
        const headingId = `${id || page || 'dashboard'}-heading`;
        headingCopy.querySelector('h2').id = headingId;
        const headingActions = createElement('div', 'panel-heading-actions');
        headingActions.append(createElement('span', 'panel-count', formatNumber(rows.length)));
        for (const action of headerActions) {
            const button = createElement('button', 'button button-primary button-small', action.label);
            button.type = 'button';
            button.dataset.adminAction = action.name;
            button.dataset.entity = action.entity;
            headingActions.append(button);
        }
        heading.append(headingCopy, headingActions);
        panel.setAttribute('aria-labelledby', headingId);
        panel.append(heading);

        if (filterable) {
            const filters = createElement('div', 'panel-filters');
            const searchLabel = createElement('label', 'filter-label', `Search ${title}`);
            const search = createElement('input', 'panel-search');
            const searchId = `${id || page || 'dashboard'}-search`;
            search.id = searchId;
            search.type = 'search';
            search.placeholder = 'Search requests';
            search.autocomplete = 'off';
            search.dataset.tableSearch = '';
            searchLabel.htmlFor = searchId;

            const statusLabel = createElement('label', 'filter-label', `Filter ${title} by status`);
            const status = createElement('select', 'panel-status-filter');
            const statusId = `${id || page || 'dashboard'}-status`;
            status.id = statusId;
            status.dataset.tableStatus = '';
            statusLabel.htmlFor = statusId;
            for (const [value, label] of [
                ['', 'All statuses'],
                ['P', 'Pending'],
                ['A', 'Approved'],
                ['R', 'Rejected'],
                ['C', 'Cancelled'],
            ]) {
                const option = createElement('option', '', label);
                option.value = value;
                status.append(option);
            }
            filters.append(searchLabel, search, statusLabel, status);
            panel.append(filters);
        }

        const tableWrap = createElement('div', 'table-wrap');
        const table = createElement('table', 'data-table');
        table.setAttribute('aria-label', title);
        const thead = document.createElement('thead');
        const headerRow = document.createElement('tr');
        for (const column of columns) {
            headerRow.append(createElement('th', '', column.label));
        }
        thead.append(headerRow);
        const tbody = document.createElement('tbody');
        table.append(thead, tbody);
        tableWrap.append(table);
        const empty = createElement('div', 'empty-state');
        empty.append(
            createElement('span', 'empty-state-icon', '✧'),
            createElement('strong', '', 'Nothing to show yet'),
            createElement('span', '', emptyMessage),
        );
        const pagination = createElement('nav', 'panel-pagination');
        pagination.setAttribute('aria-label', `${title} pagination`);
        const paginationSummary = createElement('span', 'pagination-summary');
        const previous = createElement('button', 'pagination-button', 'Previous');
        previous.type = 'button';
        previous.dataset.pageChange = '-1';
        const pageLabel = createElement('span', 'pagination-summary');
        const next = createElement('button', 'pagination-button', 'Next');
        next.type = 'button';
        next.dataset.pageChange = '1';
        pagination.append(paginationSummary, previous, pageLabel, next);
        panel.append(empty, tableWrap, pagination);

        const count = heading.querySelector('.panel-count');
        panelStates.set(panel, {
            rows,
            columns,
            emptyMessage,
            search: '',
            status: '',
            currentPage: 1,
            pageSize: 8,
            count,
            empty,
            tableWrap,
            body: tbody,
            pagination,
            paginationSummary,
            previous,
            next,
            pageLabel,
        });
        updatePanel(panel);
        return panel;
    }

    function leaveTypeName(id) {
        return activeLeaveTypes.get(String(id)) || (id ? `Type #${id}` : '—');
    }

    function requestTableRows(
        requests,
        { includeEmployee = false, includeTypeName = false, actionsForRequest } = {},
    ) {
        return requests.map((request) => {
            const employeeName = request.employee_name || request.employee_username;
            const typeName = includeTypeName
                ? request.leave_type_name || leaveTypeName(request.leave_type)
                : leaveTypeName(request.leave_type);
            return {
                id: request.id,
                request: {
                    primary: `Request #${request.id}`,
                },
                employee: employeeName || '—',
                period: formatDateRange(request),
                leaveType: typeName,
                days: formatNumber(request.requested_days),
                status: request.status,
                reason: request.reason,
                actions: actionsForRequest ? actionsForRequest(request) : [],
            };
        });
    }

    function renderLeaveRequestsPanel({
        page,
        title,
        description,
        requests,
        includeEmployee,
        includeTypeName,
        actionsForRequest,
    }) {
        const columns = [
            { key: 'request', label: 'Request' },
            ...(includeEmployee ? [{ key: 'employee', label: 'Employee' }] : []),
            { key: 'period', label: 'Dates' },
            { key: 'leaveType', label: 'Leave type' },
            { key: 'days', label: 'Days' },
            { key: 'status', label: 'Status', kind: 'status' },
            { key: 'reason', label: 'Reason' },
            ...(actionsForRequest ? [{ key: 'actions', label: 'Actions', kind: 'actions' }] : []),
        ];
        const rows = requestTableRows(requests, {
            includeEmployee,
            includeTypeName,
            actionsForRequest,
        });
        return renderPanel({
            page,
            title,
            description,
            columns,
            rows,
            emptyMessage: 'New leave requests will appear here.',
            wide: true,
            filterable: true,
        });
    }

    function currentDateValue() {
        const now = new Date();
        const localOffset = now.getTimezoneOffset() * 60000;
        return new Date(now.getTime() - localOffset).toISOString().slice(0, 10);
    }

    function ownLeaveActions(request) {
        if (request.status === 'P') {
            return [{
                id: request.id,
                name: 'cancel-pending',
                label: 'Cancel',
                ariaLabel: `Cancel request ${request.id}`,
                variant: 'danger',
            }];
        }
        if (request.status === 'A' && request.start_date > currentDateValue()) {
            return [{
                id: request.id,
                name: 'request-cancellation',
                label: 'Request cancellation',
                ariaLabel: `Request cancellation for leave ${request.id}`,
            }];
        }
        return [];
    }

    function managerLeaveActions(request) {
        if (request.status !== 'P') return [];
        return [
            {
                id: request.id,
                name: 'approve-leave',
                label: 'Approve',
                ariaLabel: `Approve leave request ${request.id}`,
                variant: 'primary',
            },
            {
                id: request.id,
                name: 'reject-leave',
                label: 'Reject',
                ariaLabel: `Reject leave request ${request.id}`,
                variant: 'danger',
            },
        ];
    }

    function renderEmployeeDashboard({ balances, leaves }) {
        const currentYear = new Date().getFullYear();
        const annualBalances = balances.filter((balance) => numberValue(balance.year) === currentYear);
        const availableDays = annualBalances.reduce(
            (total, balance) => total + numberValue(balance.available),
            0,
        );

        renderStatCards([
            {
                label: 'Available this year',
                value: formatNumber(availableDays),
                caption: `${currentYear}, across leave types`,
                icon: '◈',
            },
            {
                label: 'Pending requests',
                value: formatNumber(countStatus(leaves, 'P')),
                caption: 'Awaiting a decision',
                icon: '◷',
            },
            {
                label: 'Approved requests',
                value: formatNumber(countStatus(leaves, 'A')),
                caption: 'Leave approved',
                icon: '✓',
            },
            {
                label: 'Total requests',
                value: formatNumber(leaves.length),
                caption: `${formatNumber(countStatus(leaves, 'R'))} rejected · ${formatNumber(countStatus(leaves, 'C'))} cancelled`,
                icon: '≡',
            },
        ]);

        elements.dashboardPanels.replaceChildren(
            renderLeaveRequestsPanel({
                page: 'leave',
                title: 'Recent leave requests',
                description: 'Your latest requests and their current status',
                requests: leaves,
                actionsForRequest: ownLeaveActions,
            }),
            renderPanel({
                id: 'employee-balance-panel',
                page: 'balances',
                title: 'Leave balances',
                description: 'Your available allowance by leave type and year',
                columns: [
                    { key: 'leaveType', label: 'Leave type' },
                    { key: 'year', label: 'Year' },
                    { key: 'allocated', label: 'Allocated' },
                    { key: 'used', label: 'Used' },
                    { key: 'available', label: 'Available' },
                ],
                rows: balances.map((balance) => ({
                    leaveType: balance.leave_type_name || leaveTypeName(balance.leave_type),
                    year: balance.year,
                    allocated: formatNumber(balance.total_allocated),
                    used: formatNumber(balance.used),
                    available: formatNumber(balance.available),
                })),
                emptyMessage: 'Your administrator has not configured any leave balances.',
            }),
        );
    }

    function renderManagerDashboard({ leaves, cancellations, ownLeaves, ownBalances }) {
        const pendingCancellations = cancellations.filter(
            (cancellation) => cancellation.status === 'P',
        );
        renderStatCards([
            {
                label: 'Pending approvals',
                value: formatNumber(countStatus(leaves, 'P')),
                caption: 'Team requests awaiting review',
                icon: '◷',
            },
            {
                label: 'Team requests',
                value: formatNumber(leaves.length),
                caption: 'Requests visible to you',
                icon: '≡',
            },
            {
                label: 'Approved',
                value: formatNumber(countStatus(leaves, 'A')),
                caption: 'Team leave approved',
                icon: '✓',
            },
            {
                label: 'Rejected',
                value: formatNumber(countStatus(leaves, 'R')),
                caption: 'Team leave rejected',
                icon: '×',
            },
            {
                label: 'Pending cancellations',
                value: formatNumber(pendingCancellations.length),
                caption: 'Awaiting cancellation review',
                icon: '↶',
            },
        ]);

        const cancellationRows = cancellations.map((cancellation) => ({
            id: cancellation.id,
            cancellation: `Cancellation #${cancellation.id}`,
            leaveRequest: `Request #${cancellation.leave_request}`,
            reason: cancellation.reason,
            status: cancellation.status,
            actions: cancellation.status === 'P'
                ? [
                    {
                        id: cancellation.id,
                        name: 'approve-cancellation',
                        label: 'Approve',
                        ariaLabel: `Approve cancellation request ${cancellation.id}`,
                        variant: 'primary',
                    },
                    {
                        id: cancellation.id,
                        name: 'reject-cancellation',
                        label: 'Reject',
                        ariaLabel: `Reject cancellation request ${cancellation.id}`,
                        variant: 'danger',
                    },
                ]
                : [],
        }));
        elements.dashboardPanels.replaceChildren(
            renderLeaveRequestsPanel({
                page: 'team',
                title: 'Team leave requests',
                description: 'Review leave requests from your team.',
                requests: leaves,
                includeEmployee: true,
                actionsForRequest: managerLeaveActions,
            }),
            renderPanel({
                page: 'cancellations',
                title: 'Cancellation requests',
                description: 'Requests submitted for cancellation review',
                columns: [
                    { key: 'cancellation', label: 'Cancellation' },
                    { key: 'leaveRequest', label: 'Leave request' },
                    { key: 'reason', label: 'Reason' },
                    { key: 'status', label: 'Status', kind: 'status' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: cancellationRows,
                emptyMessage: 'There are no cancellation requests to review.',
                filterable: true,
            }),
            renderLeaveRequestsPanel({
                page: 'my-leave',
                title: 'My leave requests',
                description: 'Your own leave, separate from team requests',
                requests: ownLeaves,
                actionsForRequest: ownLeaveActions,
            }),
            renderPanel({
                page: 'my-balances',
                title: 'My leave balances',
                description: 'Your available allowance by leave type and year',
                columns: [
                    { key: 'leaveType', label: 'Leave type' },
                    { key: 'year', label: 'Year' },
                    { key: 'allocated', label: 'Allocated' },
                    { key: 'used', label: 'Used' },
                    { key: 'available', label: 'Available' },
                ],
                rows: ownBalances.map((balance) => ({
                    leaveType: balance.leave_type_name || leaveTypeName(balance.leave_type),
                    year: balance.year,
                    allocated: formatNumber(balance.total_allocated),
                    used: formatNumber(balance.used),
                    available: formatNumber(balance.available),
                })),
                emptyMessage: 'Your administrator has not configured any leave balances.',
            }),
        );
    }

    function renderAdminDashboard({
        employees,
        leaves,
        balances,
        transactions,
        departments,
        leaveTypes,
        holidays,
        policy,
    }) {
        adminData = {
            employees,
            leaves,
            balances,
            transactions,
            departments,
            leaveTypes,
            holidays,
            policy,
        };
        const departmentById = new Map(
            departments.map((department) => [department.id, department.name]),
        );
        const profileById = new Map(employees.map((employee) => [employee.id, employee]));

        renderStatCards([
            {
                label: 'People profiles',
                value: formatNumber(employees.length),
                caption: 'Profiles configured',
                icon: '♙',
            },
            {
                label: 'Total requests',
                value: formatNumber(leaves.length),
                caption: 'Across all employees',
                icon: '≡',
            },
            {
                label: 'Pending',
                value: formatNumber(countStatus(leaves, 'P')),
                caption: 'Awaiting manager review',
                icon: '◷',
            },
            {
                label: 'Approved',
                value: formatNumber(countStatus(leaves, 'A')),
                caption: 'Approved leave requests',
                icon: '✓',
            },
            {
                label: 'Rejected',
                value: formatNumber(countStatus(leaves, 'R')),
                caption: 'Rejected leave requests',
                icon: '×',
            },
        ]);

        const employeeRows = employees.map((employee) => ({
            id: employee.id,
            employee: {
                primary: employee.first_name || employee.last_name
                    ? `${employee.first_name || ''} ${employee.last_name || ''}`.trim()
                    : employee.username,
                secondary: `${employee.username} · ${employee.employee_id}`,
            },
            role: employee.role,
            department: departmentById.get(employee.department) || '—',
            manager: profileById.get(employee.manager)?.username || '—',
            accountStatus: employee.is_active ? 'Active' : 'Inactive',
            actions: [{
                adminAction: true,
                entity: 'employee',
                id: employee.id,
                name: 'edit',
                label: 'Edit',
                ariaLabel: `Edit ${employee.username}`,
            }],
        }));
        const balanceRows = balances.map((balance) => ({
            id: balance.id,
            employee: balance.employee_username || `User #${balance.employee}`,
            leaveType: balance.leave_type_name || leaveTypeName(balance.leave_type),
            year: balance.year,
            allocated: formatNumber(balance.total_allocated),
            used: formatNumber(balance.used),
            available: formatNumber(balance.available),
            actions: [{
                adminAction: true,
                entity: 'balance',
                id: balance.id,
                name: 'edit',
                label: 'Edit allocation',
                ariaLabel: `Edit allocation for ${balance.employee_username || balance.employee}`,
            }],
        }));
        const transactionTypeLabels = {
            D: 'Deduction',
            R: 'Restoration',
            L: 'Allocation',
            U: 'De-allocation',
        };
        const transactionRows = transactions.map((transaction) => ({
            transaction: transactionTypeLabels[transaction.transaction_type] || 'Transaction',
            days: formatNumber(transaction.days),
            description: transaction.description,
            created: transaction.created_at
                ? formatDate(transaction.created_at.slice(0, 10))
                : '—',
        }));
        const departmentRows = departments.map((department) => ({
            id: department.id,
            name: department.name,
            actions: [{
                adminAction: true,
                entity: 'department',
                id: department.id,
                name: 'edit',
                label: 'Edit',
                ariaLabel: `Edit department ${department.name}`,
            }],
        }));
        const leaveTypeRows = leaveTypes.map((leaveType) => ({
            id: leaveType.id,
            name: leaveType.name,
            active: leaveType.is_active ? 'Active' : 'Inactive',
            actions: [{
                adminAction: true,
                entity: 'leave-type',
                id: leaveType.id,
                name: 'edit',
                label: 'Edit',
                ariaLabel: `Edit leave type ${leaveType.name}`,
            }],
        }));
        const holidayRows = holidays.map((holiday) => ({
            id: holiday.id,
            date: formatDate(holiday.date),
            name: holiday.name,
            actions: [
                {
                    adminAction: true,
                    entity: 'holiday',
                    id: holiday.id,
                    name: 'edit',
                    label: 'Edit',
                    ariaLabel: `Edit holiday ${holiday.name}`,
                },
                {
                    adminAction: true,
                    entity: 'holiday',
                    id: holiday.id,
                    name: 'delete',
                    label: 'Delete',
                    ariaLabel: `Delete holiday ${holiday.name}`,
                },
            ],
        }));
        const policyRows = [{
            weekends: policy.count_weekends ? 'Counted' : 'Excluded',
            holidays: policy.count_public_holidays ? 'Counted' : 'Excluded',
            pastDates: policy.allow_past_dates ? 'Allowed' : 'Not allowed',
            approvedCancellation: policy.allow_approved_cancellation ? 'Allowed' : 'Not allowed',
            actions: [{
                adminAction: true,
                entity: 'policy',
                name: 'edit',
                label: 'Edit policy',
                ariaLabel: 'Edit leave policy',
            }],
        }];

        elements.dashboardPanels.replaceChildren(
            renderLeaveRequestsPanel({
                page: 'requests',
                title: 'Recent leave requests',
                description: 'System-wide request activity',
                requests: leaves,
                includeEmployee: true,
                includeTypeName: true,
            }),
            renderPanel({
                page: 'employees',
                title: 'People',
                description: 'Employee and manager profiles',
                columns: [
                    { key: 'employee', label: 'Employee' },
                    { key: 'role', label: 'Role' },
                    { key: 'department', label: 'Department' },
                    { key: 'manager', label: 'Manager' },
                    { key: 'accountStatus', label: 'Account' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: employeeRows,
                emptyMessage: 'No employee profiles have been configured.',
                headerActions: [{
                    entity: 'employee',
                    name: 'create',
                    label: 'Add employee',
                }],
            }),
            renderPanel({
                page: 'balances',
                title: 'Leave balances',
                description: 'Configured allowances and remaining days',
                columns: [
                    { key: 'employee', label: 'Employee' },
                    { key: 'leaveType', label: 'Leave type' },
                    { key: 'year', label: 'Year' },
                    { key: 'allocated', label: 'Allocated' },
                    { key: 'used', label: 'Used' },
                    { key: 'available', label: 'Available' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: balanceRows,
                emptyMessage: 'No leave balances have been configured.',
                headerActions: [{
                    entity: 'balance',
                    name: 'create',
                    label: 'Allocate leave',
                }],
            }),
            renderPanel({
                page: 'leave-setup',
                title: 'Leave policy',
                description: 'Organization-wide leave rules',
                columns: [
                    { key: 'weekends', label: 'Weekends' },
                    { key: 'holidays', label: 'Public holidays' },
                    { key: 'pastDates', label: 'Past dates' },
                    { key: 'approvedCancellation', label: 'Approved cancellation' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: policyRows,
            }),
            renderPanel({
                page: 'leave-types',
                title: 'Leave types',
                description: 'Available and inactive request categories',
                columns: [
                    { key: 'name', label: 'Name' },
                    { key: 'active', label: 'Availability' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: leaveTypeRows,
                emptyMessage: 'No leave types have been configured.',
                headerActions: [{
                    entity: 'leave-type',
                    name: 'create',
                    label: 'Add leave type',
                }],
            }),
            renderPanel({
                page: 'departments',
                title: 'Departments',
                description: 'Organization departments',
                columns: [
                    { key: 'name', label: 'Name' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: departmentRows,
                emptyMessage: 'No departments have been configured.',
                headerActions: [{
                    entity: 'department',
                    name: 'create',
                    label: 'Add department',
                }],
            }),
            renderPanel({
                page: 'holidays',
                title: 'Public holidays',
                description: 'Dates excluded by the current leave policy',
                columns: [
                    { key: 'date', label: 'Date' },
                    { key: 'name', label: 'Holiday' },
                    { key: 'actions', label: 'Actions', kind: 'actions' },
                ],
                rows: holidayRows,
                emptyMessage: 'No public holidays have been configured.',
                headerActions: [{
                    entity: 'holiday',
                    name: 'create',
                    label: 'Add holiday',
                }],
            }),
            renderPanel({
                page: 'audit',
                title: 'Recent balance activity',
                description: 'Audited leave balance transactions',
                columns: [
                    { key: 'transaction', label: 'Activity' },
                    { key: 'days', label: 'Days' },
                    { key: 'description', label: 'Description' },
                    { key: 'created', label: 'Date' },
                ],
                rows: transactionRows,
                emptyMessage: 'There are no balance transactions yet.',
            }),
        );
    }

    async function loadDashboard(role = activeRole) {
        if (!role) return;
        elements.dashboardLoading.hidden = false;
        elements.dashboardError.hidden = true;
        elements.dashboardData.hidden = true;

        try {
            if (role === 'employee') {
                const [balances, leaves, leaveTypes] = await Promise.all([
                    fetchAllPages('/employees/me/balance/'),
                    fetchAllPages('/leaves/'),
                    fetchAllPages('/leave-types/'),
                ]);
                activeLeaveTypes = new Map(
                    leaveTypes.map((leaveType) => [String(leaveType.id), leaveType.name]),
                );
                populateLeaveTypes(leaveTypes);
                renderEmployeeDashboard({ balances, leaves });
            } else if (role === 'manager') {
                const [leaves, cancellations, ownLeaves, ownBalances, leaveTypes] = await Promise.all([
                    fetchAllPages('/manager/leaves/'),
                    fetchAllPages('/manager/cancellations/'),
                    fetchAllPages('/leaves/'),
                    fetchAllPages('/employees/me/balance/'),
                    fetchAllPages('/leave-types/'),
                ]);
                activeLeaveTypes = new Map(
                    leaveTypes.map((leaveType) => [String(leaveType.id), leaveType.name]),
                );
                populateLeaveTypes(leaveTypes);
                renderManagerDashboard({
                    leaves,
                    cancellations,
                    ownLeaves,
                    ownBalances,
                });
            } else if (role === 'admin') {
                const [
                    employees,
                    leaves,
                    balances,
                    transactions,
                    departments,
                    leaveTypes,
                    holidays,
                    policy,
                ] = await Promise.all([
                    fetchAllPages('/admin/employees/'),
                    fetchAllPages('/admin/leaves/'),
                    fetchAllPages('/admin/balances/'),
                    fetchAllPages('/admin/transactions/'),
                    fetchAllPages('/admin/departments/'),
                    fetchAllPages('/admin/leave-types/'),
                    fetchAllPages('/admin/holidays/'),
                    apiRequest('/admin/policy/'),
                ]);
                activeLeaveTypes = new Map(
                    leaveTypes.map((leaveType) => [String(leaveType.id), leaveType.name]),
                );
                renderAdminDashboard({
                    employees,
                    leaves,
                    balances,
                    transactions,
                    departments,
                    leaveTypes,
                    holidays,
                    policy,
                });
            } else {
                throw new Error('Your account role is not supported by this workspace.');
            }
            elements.dashboardData.hidden = false;
        } catch (error) {
            elements.dashboardErrorMessage.textContent = error.message
                || 'Please try again in a moment.';
            elements.dashboardError.hidden = false;
        } finally {
            elements.dashboardLoading.hidden = true;
        }
    }

    function setLeaveFormError(message) {
        elements.leaveFormError.textContent = message;
        elements.leaveFormError.hidden = !message;
    }

    function populateLeaveTypes(leaveTypes) {
        const select = elements.leaveTypeSelect;
        select.replaceChildren(createElement('option', '', 'Choose a leave type'));
        select.firstElementChild.value = '';
        select.firstElementChild.disabled = true;
        select.firstElementChild.selected = true;

        for (const leaveType of leaveTypes) {
            const option = createElement('option', '', leaveType.name);
            option.value = leaveType.id;
            select.append(option);
        }
        elements.submitLeaveForm.disabled = leaveTypes.length === 0;
        setLeaveFormError(
            leaveTypes.length ? '' : 'No active leave types are available. Please contact an administrator.',
        );
    }

    function openLeaveForm() {
        elements.leaveFormPanel.hidden = false;
        elements.leaveTypeSelect.focus();
        elements.leaveFormPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function closeLeaveForm() {
        elements.leaveFormPanel.hidden = true;
        elements.openLeaveForm.focus();
    }

    async function handleLeaveFormSubmit(event) {
        event.preventDefault();
        setLeaveFormError('');
        const startDate = elements.leaveStartDate.value;
        const endDate = elements.leaveEndDate.value;
        const reason = elements.leaveReason.value.trim();

        elements.leaveEndDate.setCustomValidity(
            startDate && endDate && endDate < startDate
                ? 'End date must be on or after the start date.'
                : '',
        );
        elements.leaveReason.setCustomValidity(
            reason ? '' : 'Please enter a reason for your request.',
        );
        if (!elements.leaveForm.reportValidity()) return;

        elements.submitLeaveForm.disabled = true;
        elements.submitLeaveForm.textContent = 'Submitting…';
        try {
            await apiRequest('/leaves/', {
                method: 'POST',
                body: JSON.stringify({
                    leave_type: elements.leaveTypeSelect.value,
                    start_date: startDate,
                    end_date: endDate,
                    reason,
                }),
            });
            elements.leaveForm.reset();
            elements.leaveFormPanel.hidden = true;
            showToast('Your leave request has been submitted.', 'success');
            await loadDashboard();
        } catch (error) {
            setLeaveFormError(error.message || 'Unable to submit your leave request.');
        } finally {
            elements.submitLeaveForm.disabled = activeLeaveTypes.size === 0;
            elements.submitLeaveForm.textContent = 'Submit request';
        }
    }

    const workflowDialogOptions = {
        'cancel-pending': {
            title: 'Cancel this pending request?',
            description: 'This will withdraw your pending leave request.',
            confirm: 'Cancel request',
            variant: 'danger',
        },
        'request-cancellation': {
            title: 'Request cancellation?',
            description: 'Your manager will review the reason for cancelling this approved leave.',
            confirm: 'Send request',
            reasonLabel: 'Reason for cancellation',
            variant: 'primary',
        },
        'approve-leave': {
            title: 'Approve this leave request?',
            description: 'The request will be approved and the employee’s leave balance updated.',
            confirm: 'Approve request',
            variant: 'primary',
        },
        'reject-leave': {
            title: 'Reject this leave request?',
            description: 'A reason is required and will be included in the decision.',
            confirm: 'Reject request',
            reasonLabel: 'Rejection reason',
            variant: 'danger',
        },
        'approve-cancellation': {
            title: 'Approve this cancellation?',
            description: 'The approved leave will be cancelled and its balance restored.',
            confirm: 'Approve cancellation',
            variant: 'primary',
        },
        'reject-cancellation': {
            title: 'Reject this cancellation?',
            description: 'A reason is required and will be included in the decision.',
            confirm: 'Reject cancellation',
            reasonLabel: 'Rejection reason',
            variant: 'danger',
        },
    };

    function openWorkflowDialog(action, id) {
        const options = workflowDialogOptions[action];
        if (!options) return;
        pendingWorkflowAction = { action, id };
        elements.dialogEyebrow.textContent = activeRole === 'manager'
            ? 'Team review'
            : 'Leave request';
        elements.dialogTitle.textContent = options.title;
        elements.dialogDescription.textContent = options.description;
        elements.dialogConfirm.textContent = options.confirm;
        elements.dialogConfirm.className = `button button-${options.variant}`;
        elements.dialogReasonLabel.textContent = options.reasonLabel || 'Reason';
        elements.dialogReason.value = '';
        elements.dialogReason.required = Boolean(options.reasonLabel);
        elements.dialogReason.setCustomValidity('');
        elements.dialogReasonField.hidden = !options.reasonLabel;
        elements.dialogError.hidden = true;
        elements.dialogError.textContent = '';
        elements.workflowDialog.showModal();
        if (options.reasonLabel) elements.dialogReason.focus();
        else elements.dialogConfirm.focus();
    }

    function workflowRequest(action, id, reason) {
        const encodedId = encodeURIComponent(id);
        switch (action) {
            case 'cancel-pending':
                return {
                    path: `/leaves/${encodedId}/cancel/`,
                    body: {},
                };
            case 'request-cancellation':
                return {
                    path: `/leaves/${encodedId}/cancel/`,
                    body: { reason },
                };
            case 'approve-leave':
                return {
                    path: `/manager/leaves/${encodedId}/approve/`,
                    body: {},
                };
            case 'reject-leave':
                return {
                    path: `/manager/leaves/${encodedId}/reject/`,
                    body: { rejection_reason: reason },
                };
            case 'approve-cancellation':
                return {
                    path: `/manager/cancellations/${encodedId}/approve/`,
                    body: {},
                };
            case 'reject-cancellation':
                return {
                    path: `/manager/cancellations/${encodedId}/reject/`,
                    body: { rejection_reason: reason },
                };
            default:
                throw new Error('This action is not available.');
        }
    }

    async function handleWorkflowSubmit(event) {
        event.preventDefault();
        if (!pendingWorkflowAction) return;
        const options = workflowDialogOptions[pendingWorkflowAction.action];
        const reason = elements.dialogReason.value.trim();
        elements.dialogReason.setCustomValidity(
            options.reasonLabel && !reason ? 'Please provide a reason.' : '',
        );
        if (!elements.workflowDialogForm.reportValidity()) return;

        elements.dialogConfirm.disabled = true;
        elements.dialogError.hidden = true;
        try {
            const request = workflowRequest(
                pendingWorkflowAction.action,
                pendingWorkflowAction.id,
                reason,
            );
            await apiRequest(request.path, {
                method: 'POST',
                body: JSON.stringify(request.body),
            });
            elements.workflowDialog.close();
            pendingWorkflowAction = null;
            showToast('The request was updated successfully.', 'success');
            await loadDashboard();
        } catch (error) {
            elements.dialogError.textContent = error.message
                || 'Unable to complete this action.';
            elements.dialogError.hidden = false;
        } finally {
            elements.dialogConfirm.disabled = false;
        }
    }

    function addAdminField({
        name,
        label,
        type = 'text',
        value,
        required = false,
        options,
        min,
        max,
        minLength,
        maxLength,
        wide = false,
    }) {
        const wrapper = createElement('div', `field${wide ? ' field-wide' : ''}${type === 'checkbox' ? ' field-checkbox' : ''}`);
        const input = document.createElement(type === 'textarea' || type === 'select' ? type : 'input');
        input.id = `admin-${name}`;
        input.name = name;
        if (type !== 'textarea' && type !== 'select') input.type = type;
        if (type === 'textarea') input.rows = 3;
        if (required) input.required = true;
        if (min !== undefined) input.min = String(min);
        if (max !== undefined) input.max = String(max);
        if (minLength !== undefined) input.minLength = minLength;
        if (maxLength !== undefined) input.maxLength = maxLength;

        if (type === 'select') {
            for (const optionData of options || []) {
                const option = createElement('option', '', optionData.label);
                option.value = optionData.value;
                input.append(option);
            }
            input.value = value === undefined || value === null ? '' : String(value);
        } else if (type === 'checkbox') {
            input.checked = Boolean(value);
        } else if (value !== undefined && value !== null) {
            input.value = String(value);
        }

        const fieldLabel = createElement('label', '', label);
        fieldLabel.htmlFor = input.id;
        if (type === 'checkbox') {
            wrapper.append(input, fieldLabel);
        } else {
            wrapper.append(fieldLabel, input);
        }
        elements.adminDialogFields.append(wrapper);
    }

    function employeeAdminFields(record) {
        const isCreate = !record;
        const departmentOptions = [
            { value: '', label: 'No department' },
            ...adminData.departments.map((department) => ({
                value: department.id,
                label: department.name,
            })),
        ];
        const managerOptions = [
            { value: '', label: 'No manager' },
            ...adminData.employees
                .filter((employee) => (
                    employee.role === 'manager' && (!record || employee.id !== record.id)
                ))
                .map((manager) => ({
                    value: manager.id,
                    label: `${manager.username} (${manager.employee_id})`,
                })),
        ];

        if (isCreate) {
            addAdminField({
                name: 'username',
                label: 'Username',
                required: true,
                maxLength: 150,
            });
            addAdminField({
                name: 'password',
                label: 'Temporary password',
                type: 'password',
                required: true,
                minLength: 8,
                wide: true,
            });
            addAdminField({
                name: 'email',
                label: 'Email',
                type: 'email',
                required: true,
            });
        } else {
            addAdminField({
                name: 'email',
                label: 'Email',
                type: 'email',
                value: record.email,
            });
        }
        addAdminField({
            name: 'first_name',
            label: 'First name',
            value: record && record.first_name,
            maxLength: 150,
        });
        addAdminField({
            name: 'last_name',
            label: 'Last name',
            value: record && record.last_name,
            maxLength: 150,
        });
        addAdminField({
            name: 'employee_id',
            label: 'Employee ID',
            value: record && record.employee_id,
            required: isCreate,
            maxLength: 50,
        });
        addAdminField({
            name: 'role',
            label: 'Role',
            type: 'select',
            required: true,
            value: record ? record.role : 'employee',
            options: [
                { value: 'employee', label: 'Employee' },
                { value: 'manager', label: 'Manager' },
                { value: 'admin', label: 'Admin' },
            ],
        });
        addAdminField({
            name: 'department',
            label: 'Department',
            type: 'select',
            value: record && record.department,
            options: departmentOptions,
        });
        addAdminField({
            name: 'manager',
            label: 'Reports to',
            type: 'select',
            value: record && record.manager,
            options: managerOptions,
        });
        addAdminField({
            name: 'is_active',
            label: 'Account is active',
            type: 'checkbox',
            value: record ? record.is_active : true,
            wide: true,
        });
    }

    function openAdminDialog(entity, action, recordId) {
        const sourceByEntity = {
            employee: adminData.employees,
            department: adminData.departments,
            'leave-type': adminData.leaveTypes,
            holiday: adminData.holidays,
            balance: adminData.balances,
        };
        const isCreate = action === 'create';
        const record = isCreate || entity === 'policy'
            ? (entity === 'policy' ? adminData.policy : null)
            : sourceByEntity[entity].find((item) => item.id === Number(recordId));
        if (!isCreate && entity !== 'policy' && !record) {
            showToast('This record is no longer available. Refresh and try again.', 'error');
            return;
        }

        pendingAdminAction = { entity, action, recordId, record };
        elements.adminDialogFields.replaceChildren();
        elements.adminDialogError.hidden = true;
        elements.adminDialogError.textContent = '';
        elements.adminDialogTitle.textContent = entityDialogTitle(entity, action);
        elements.adminDialogDescription.textContent = entityDialogDescription(entity, action);
        elements.adminDialogSubmit.textContent = action === 'create'
            ? `Create ${entityDisplayName(entity)}`
            : action === 'delete'
                ? 'Delete holiday'
                : 'Save changes';
        elements.adminDialogSubmit.className = action === 'delete'
            ? 'button button-danger'
            : 'button button-primary';

        if (action === 'delete') {
            elements.adminDialogFields.append(
                createElement(
                    'p',
                    'delete-confirmation',
                    `Delete “${record.name}” on ${formatDate(record.date)}? This cannot be undone.`,
                ),
            );
        } else if (entity === 'employee') {
            employeeAdminFields(record);
        } else if (entity === 'department') {
            addAdminField({
                name: 'name',
                label: 'Department name',
                value: record && record.name,
                required: true,
                maxLength: 100,
                wide: true,
            });
        } else if (entity === 'leave-type') {
            addAdminField({
                name: 'name',
                label: 'Leave type name',
                value: record && record.name,
                required: true,
                maxLength: 100,
                wide: true,
            });
            addAdminField({
                name: 'is_active',
                label: 'Available for new requests',
                type: 'checkbox',
                value: record ? record.is_active : true,
                wide: true,
            });
        } else if (entity === 'holiday') {
            addAdminField({
                name: 'date',
                label: 'Date',
                type: 'date',
                value: record && record.date,
                required: true,
            });
            addAdminField({
                name: 'name',
                label: 'Holiday name',
                value: record && record.name,
                required: true,
                maxLength: 150,
            });
        } else if (entity === 'balance') {
            if (isCreate) {
                addAdminField({
                    name: 'employee',
                    label: 'Employee',
                    type: 'select',
                    required: true,
                    options: [
                        { value: '', label: 'Choose an employee' },
                        ...adminData.employees.map((employee) => ({
                            value: employee.user_id,
                            label: `${employee.username} (${employee.employee_id})`,
                        })),
                    ],
                });
                addAdminField({
                    name: 'leave_type',
                    label: 'Leave type',
                    type: 'select',
                    required: true,
                    options: [
                        { value: '', label: 'Choose a leave type' },
                        ...adminData.leaveTypes.map((leaveType) => ({
                            value: leaveType.id,
                            label: `${leaveType.name}${leaveType.is_active ? '' : ' (inactive)'}`,
                        })),
                    ],
                });
                addAdminField({
                    name: 'year',
                    label: 'Year',
                    type: 'number',
                    value: new Date().getFullYear(),
                    required: true,
                    min: 1,
                    max: 32767,
                });
            }
            addAdminField({
                name: 'total_allocated',
                label: 'Total allocated days',
                type: 'number',
                value: record && record.total_allocated,
                required: true,
                min: 0,
            });
        } else if (entity === 'policy') {
            addAdminField({
                name: 'count_weekends',
                label: 'Count weekends as leave days',
                type: 'checkbox',
                value: record.count_weekends,
                wide: true,
            });
            addAdminField({
                name: 'count_public_holidays',
                label: 'Count public holidays as leave days',
                type: 'checkbox',
                value: record.count_public_holidays,
                wide: true,
            });
            addAdminField({
                name: 'allow_past_dates',
                label: 'Allow leave starting in the past',
                type: 'checkbox',
                value: record.allow_past_dates,
                wide: true,
            });
            addAdminField({
                name: 'allow_approved_cancellation',
                label: 'Allow cancellation requests for approved leave',
                type: 'checkbox',
                value: record.allow_approved_cancellation,
                wide: true,
            });
        }

        elements.adminDialog.showModal();
        const firstField = elements.adminDialogFields.querySelector('input, select, textarea');
        if (firstField) firstField.focus();
        else elements.adminDialogSubmit.focus();
    }

    function entityDialogTitle(entity, action) {
        if (action === 'delete') return 'Delete public holiday?';
        const verb = action === 'create' ? 'Add' : entity === 'policy' ? 'Update' : 'Edit';
        return `${verb} ${entityDisplayName(entity)}`;
    }

    function entityDialogDescription(entity, action) {
        if (action === 'delete') return 'The holiday will be removed from the configured calendar.';
        const descriptions = {
            employee: action === 'create'
                ? 'Create an account and assign its organization role.'
                : 'Update profile details and account access.',
            department: 'Keep department information consistent across employee profiles.',
            'leave-type': 'Control which leave categories can be selected for new requests.',
            holiday: 'Set a public holiday date used by leave calculations.',
            balance: 'Update the employee’s annual leave allocation.',
            policy: 'These rules affect how new leave requests are calculated.',
        };
        return descriptions[entity] || '';
    }

    function entityDisplayName(entity) {
        return {
            employee: 'employee',
            department: 'department',
            'leave-type': 'leave type',
            holiday: 'public holiday',
            balance: 'leave balance',
            policy: 'leave policy',
        }[entity] || 'record';
    }

    function readAdminForm() {
        const data = {};
        for (const field of elements.adminDialogFields.querySelectorAll('input, select, textarea')) {
            if (field.type === 'checkbox') {
                data[field.name] = field.checked;
            } else if (field.type === 'number') {
                data[field.name] = Number(field.value);
            } else if (field.name === 'department' || field.name === 'manager') {
                data[field.name] = field.value || null;
            } else if (field.name === 'password') {
                data[field.name] = field.value;
            } else {
                data[field.name] = field.value.trim();
            }
        }
        return data;
    }

    function adminRequestFor(action, data) {
        const { entity, action: mode, recordId } = action;
        if (mode === 'delete') {
            return {
                path: `/admin/holidays/${encodeURIComponent(recordId)}/`,
                method: 'DELETE',
            };
        }
        const endpointByEntity = {
            employee: '/admin/employees/',
            department: '/admin/departments/',
            'leave-type': '/admin/leave-types/',
            holiday: '/admin/holidays/',
            balance: '/admin/balances/',
            policy: '/admin/policy/',
        };
        const path = entity === 'policy'
            ? endpointByEntity.policy
            : mode === 'create'
                ? endpointByEntity[entity]
                : `${endpointByEntity[entity]}${encodeURIComponent(recordId)}/`;
        return {
            path,
            method: mode === 'create' ? 'POST' : 'PATCH',
            body: data,
        };
    }

    async function handleAdminDialogSubmit(event) {
        event.preventDefault();
        if (!pendingAdminAction) return;
        if (
            pendingAdminAction.action !== 'delete'
            && !elements.adminDialogForm.reportValidity()
        ) return;

        elements.adminDialogSubmit.disabled = true;
        elements.adminDialogError.hidden = true;
        try {
            const data = pendingAdminAction.action === 'delete'
                ? undefined
                : readAdminForm();
            const request = adminRequestFor(pendingAdminAction, data);
            await apiRequest(request.path, {
                method: request.method,
                ...(request.body ? { body: JSON.stringify(request.body) } : {}),
            });
            elements.adminDialog.close();
            pendingAdminAction = null;
            showToast('Administrative changes saved.', 'success');
            await loadDashboard('admin');
        } catch (error) {
            elements.adminDialogError.textContent = error.message
                || 'Unable to save these changes.';
            elements.adminDialogError.hidden = false;
        } finally {
            elements.adminDialogSubmit.disabled = false;
        }
    }

    async function findCurrentRole() {
        try {
            const profile = await apiRequest('/employees/me/');
            if (!navigationByRole[profile.role]) {
                throw new Error('Your account role is not configured for this application.');
            }
            return { role: profile.role, profile };
        } catch (error) {
            if (!(error instanceof ApiError) || error.status !== 404) throw error;

            // Superusers can use the admin API even if no employee profile exists.
            await apiRequest('/admin/employees/');
            return {
                role: 'admin',
                profile: { username: 'Administrator', role: 'admin' },
            };
        }
    }

    function getDisplayName(profile) {
        const fullName = [profile.first_name, profile.last_name].filter(Boolean).join(' ').trim();
        return fullName || profile.username || 'Signed in';
    }

    function renderNavigation(role) {
        const links = navigationByRole[role] || [];
        elements.sidebarNav.replaceChildren();
        for (const item of links) {
            const link = document.createElement('a');
            link.className = 'nav-link';
            link.href = `#${item.page}`;
            link.dataset.page = item.page;
            link.setAttribute('aria-current', item.page === 'overview' ? 'page' : 'false');

            const icon = document.createElement('span');
            icon.className = 'nav-icon';
            icon.setAttribute('aria-hidden', 'true');
            icon.textContent = item.icon;
            const label = document.createElement('span');
            label.textContent = item.label;
            link.append(icon, label);
            elements.sidebarNav.append(link);
        }
    }

    function showDashboard(role, profile) {
        activeRole = role;
        activeProfile = profile;
        const name = getDisplayName(profile);
        elements.loginView.hidden = true;
        elements.loadingView.hidden = true;
        elements.dashboardView.hidden = false;
        elements.sidebar.hidden = false;
        elements.userMenu.hidden = false;
        elements.userName.textContent = name;
        elements.userRole.textContent = role;
        elements.userAvatar.textContent = name.charAt(0).toUpperCase();
        elements.sidebarRole.textContent = roleLabels[role] || 'Workspace';
        elements.pageTitle.textContent = `Welcome, ${name.split(' ')[0]}`;
        elements.pageDescription.textContent = roleLabels[role] || 'Your leave management workspace';
        elements.pageEyebrow.textContent = 'Leave overview';
        elements.openLeaveForm.hidden = role !== 'employee' && role !== 'manager';
        elements.leaveFormPanel.hidden = true;
        renderNavigation(role);
        closeMobileNavigation();
        loadDashboard(role);
    }

    function showLogin() {
        activeRole = null;
        activeProfile = null;
        elements.loginView.hidden = false;
        elements.loadingView.hidden = true;
        elements.dashboardView.hidden = true;
        elements.sidebar.hidden = true;
        elements.userMenu.hidden = true;
        elements.openLeaveForm.hidden = true;
        elements.leaveFormPanel.hidden = true;
        if (elements.workflowDialog.open) elements.workflowDialog.close();
        if (elements.adminDialog.open) elements.adminDialog.close();
        pendingWorkflowAction = null;
        pendingAdminAction = null;
        elements.loginForm.reset();
        elements.leaveForm.reset();
        setLoginError('');
        window.setTimeout(() => elements.username.focus(), 0);
    }

    async function restoreSession() {
        if (!sessionStorage.getItem(TOKEN_KEYS.access) && !sessionStorage.getItem(TOKEN_KEYS.refresh)) {
            showLogin();
            return;
        }
        elements.loginView.hidden = true;
        elements.loadingView.hidden = false;
        try {
            const { role, profile } = await findCurrentRole();
            showDashboard(role, profile);
        } catch (error) {
            clearTokens();
            showLogin();
            if (error instanceof ApiError && error.status === 403) {
                setLoginError('Your account does not have permission to access this workspace.');
            } else if (error instanceof ApiError && error.status === 404) {
                setLoginError('Your employee profile is not configured. Please contact an administrator.');
            } else {
                setLoginError(error.message || 'Unable to load your workspace. Please try again.');
            }
        }
    }

    async function handleLogin(event) {
        event.preventDefault();
        setLoginError('');
        if (!elements.loginForm.reportValidity()) return;

        setLoginBusy(true);
        const formData = new FormData(elements.loginForm);
        try {
            const tokens = await apiRequest('/auth/token/', {
                method: 'POST',
                body: JSON.stringify({
                    username: formData.get('username'),
                    password: formData.get('password'),
                }),
            });
            if (!tokens.access || !tokens.refresh) {
                throw new Error('The authentication service did not return valid tokens.');
            }
            sessionStorage.setItem(TOKEN_KEYS.access, tokens.access);
            sessionStorage.setItem(TOKEN_KEYS.refresh, tokens.refresh);
            const { role, profile } = await findCurrentRole();
            showDashboard(role, profile);
        } catch (error) {
            clearTokens();
            setLoginError(
                error instanceof ApiError && error.status === 401
                    ? 'The username or password was not recognized.'
                    : error.message || 'Unable to sign in. Please try again.',
            );
        } finally {
            setLoginBusy(false);
        }
    }

    function signOut() {
        clearTokens();
        showLogin();
        showToast('You have been signed out.', 'success');
    }

    function toggleMobileNavigation(forceOpen) {
        const shouldOpen = typeof forceOpen === 'boolean'
            ? forceOpen
            : !elements.sidebar.classList.contains('is-open');
        elements.sidebar.classList.toggle('is-open', shouldOpen);
        elements.mobileBackdrop.hidden = !shouldOpen;
        elements.mobileMenuButton.setAttribute('aria-expanded', String(shouldOpen));
        elements.mobileMenuButton.setAttribute(
            'aria-label',
            shouldOpen ? 'Close navigation' : 'Open navigation',
        );
    }

    function closeMobileNavigation() {
        toggleMobileNavigation(false);
    }

    function handleNavigation(event) {
        const link = event.target.closest('.nav-link');
        if (!link) return;
        event.preventDefault();
        for (const item of elements.sidebarNav.querySelectorAll('.nav-link')) {
            item.setAttribute('aria-current', String(item === link));
        }
        closeMobileNavigation();
        if (link.dataset.page === 'overview') {
            elements.mainContent.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } else {
            const panel = elements.dashboardPanels.querySelector(
                `[data-dashboard-page="${link.dataset.page}"]`,
            );
            if (panel) {
                panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
            } else {
                showToast('This section will be available in a later implementation phase.');
            }
        }
        elements.mainContent.focus({ preventScroll: true });
    }

    function handleDashboardPanelInput(event) {
        const panel = event.target.closest('.dashboard-panel');
        if (!panel) return;
        const state = panelStates.get(panel);
        if (!state) return;
        if (event.target.matches('[data-table-search]')) {
            state.search = event.target.value.trim();
            state.currentPage = 1;
            updatePanel(panel);
        } else if (event.target.matches('[data-table-status]')) {
            state.status = event.target.value;
            state.currentPage = 1;
            updatePanel(panel);
        }
    }

    function handleDashboardPanelClick(event) {
        const pageButton = event.target.closest('[data-page-change]');
        if (pageButton) {
            const panel = pageButton.closest('.dashboard-panel');
            const state = panel && panelStates.get(panel);
            if (state) {
                state.currentPage += Number(pageButton.dataset.pageChange);
                updatePanel(panel);
            }
            return;
        }
        const adminButton = event.target.closest('button[data-admin-action]');
        if (adminButton) {
            openAdminDialog(
                adminButton.dataset.entity,
                adminButton.dataset.adminAction,
                adminButton.dataset.recordId,
            );
            return;
        }
        const actionButton = event.target.closest('button[data-action]');
        if (actionButton) {
            openWorkflowDialog(
                actionButton.dataset.action,
                actionButton.dataset.recordId,
            );
        }
    }

    function cacheElements() {
        const ids = [
            'theme-select',
            'login-view',
            'login-form',
            'username',
            'login-error',
            'login-submit',
            'loading-view',
            'dashboard-view',
            'sidebar',
            'sidebar-role',
            'sidebar-nav',
            'user-menu',
            'user-name',
            'user-role',
            'user-avatar',
            'logout-button',
            'page-title',
            'page-eyebrow',
            'page-description',
            'dashboard-loading',
            'dashboard-error',
            'dashboard-error-message',
            'dashboard-retry',
            'dashboard-data',
            'dashboard-stats',
            'dashboard-panels',
            'open-leave-form',
            'leave-form-panel',
            'leave-form',
            'leave-type-select',
            'leave-start-date',
            'leave-end-date',
            'leave-reason',
            'leave-form-error',
            'submit-leave-form',
            'cancel-leave-form',
            'close-leave-form',
            'workflow-dialog',
            'workflow-dialog-form',
            'dialog-eyebrow',
            'dialog-title',
            'dialog-description',
            'dialog-reason-field',
            'dialog-reason-label',
            'dialog-reason',
            'dialog-error',
            'dialog-confirm',
            'dialog-cancel',
            'admin-dialog',
            'admin-dialog-form',
            'admin-dialog-title',
            'admin-dialog-description',
            'admin-dialog-fields',
            'admin-dialog-error',
            'admin-dialog-submit',
            'admin-dialog-cancel',
            'toast-region',
            'mobile-menu-button',
            'mobile-backdrop',
            'main-content',
        ];
        for (const id of ids) {
            const key = id.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
            elements[key] = document.getElementById(id);
        }
    }

    function initialize() {
        cacheElements();
        elements.themeSelect.value = document.documentElement.dataset.theme;
        elements.themeSelect.addEventListener('change', () => setTheme(elements.themeSelect.value));
        elements.loginForm.addEventListener('submit', handleLogin);
        elements.logoutButton.addEventListener('click', signOut);
        elements.sidebarNav.addEventListener('click', handleNavigation);
        elements.openLeaveForm.addEventListener('click', openLeaveForm);
        elements.closeLeaveForm.addEventListener('click', closeLeaveForm);
        elements.cancelLeaveForm.addEventListener('click', closeLeaveForm);
        elements.leaveForm.addEventListener('submit', handleLeaveFormSubmit);
        elements.dashboardPanels.addEventListener('input', handleDashboardPanelInput);
        elements.dashboardPanels.addEventListener('change', handleDashboardPanelInput);
        elements.dashboardPanels.addEventListener('click', handleDashboardPanelClick);
        elements.mobileMenuButton.addEventListener('click', () => toggleMobileNavigation());
        elements.mobileBackdrop.addEventListener('click', closeMobileNavigation);
        elements.dashboardRetry.addEventListener('click', () => loadDashboard());
        elements.workflowDialogForm.addEventListener('submit', handleWorkflowSubmit);
        elements.dialogCancel.addEventListener('click', () => elements.workflowDialog.close());
        elements.adminDialogForm.addEventListener('submit', handleAdminDialogSubmit);
        elements.adminDialogCancel.addEventListener('click', () => elements.adminDialog.close());
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closeMobileNavigation();
        });
        restoreSession();
    }

    window.LeaveApp = Object.freeze({
        apiRequest,
        showToast,
        get activeRole() {
            return activeRole;
        },
        get activeProfile() {
            return activeProfile;
        },
    });

    document.addEventListener('DOMContentLoaded', initialize, { once: true });
})();
