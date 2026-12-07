/* ============================================================
   MEMBERS-SECTION.JS — Members List, Filters, Distribution
   ============================================================ */

'use strict';

let membersData      = [...MEMBERS];
let membersPage      = 1;
const MEMBERS_PER_PAGE = 10;
let membersActiveTab = 'members'; // 'members' | 'superhumane' | 'edit-log'

// Member type = first digit of the 4-digit BSL (kept in sync with bsl_series_for in server/app.py).
const BSL_SERIES = [
  ['1', 'Initiated – Male (1xxx)'],
  ['2', 'Initiated – Female (2xxx)'],
  ['3', 'Jigyasu (3xxx)'],
  ['4', 'Children (4xxx)'],
  ['5', 'Others (5xxx)'],
  ['6', 'Other Branch (6xxx)'],
  ['none', 'No / invalid BSL'],
];
function bslSeriesOf(m) {
  const bsl = String(m.bslno ?? '').trim();
  return /^[1-9]\d{3}$/.test(bsl) ? bsl[0] : 'none';
}

/* Superhumane tab state */
let superhumaneAllData  = [];
let superhumaneFiltered = [];
let superhumanePage     = 1;
const SH_PER_PAGE       = 10;

/* Set a button into loading/done state */
function setButtonLoading(btn, loading, loadingLabel) {
  if (!btn) return;
  if (loading) {
    btn.dataset.origHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<span class="btn-spinner"></span>${loadingLabel || btn.innerHTML}`;
  } else {
    btn.disabled = false;
    btn.innerHTML = btn.dataset.origHtml || btn.innerHTML;
  }
}

function renderClaimMemberPrompt(container) {
  container.innerHTML = `
    <div style="max-width:460px;margin:48px auto;padding:28px;background:var(--bg-card);border-radius:12px;box-shadow:0 2px 10px rgba(0,0,0,0.06)">
      <div style="font-weight:700;font-size:1.05rem;margin-bottom:8px">Link Your Member Record</div>
      <div style="color:var(--txt-muted);font-size:0.9rem;line-height:1.6;margin-bottom:18px">
        Your account isn't linked to a member record yet. Enter your UID or Branch ID to connect it — you only need to do this once.
      </div>
      <div class="form-field">
        <label>UID or Branch ID</label>
        <input id="claimIdentifier" placeholder="e.g. 2655 or MTA1995122319707" />
      </div>
      <div class="form-field">
        <label>Confirm your password</label>
        <input id="claimPassword" type="password" placeholder="Your account password" />
      </div>
      <div id="claimError" style="display:none;color:var(--clr-red,#dc2626);font-size:0.85rem;margin:10px 0"></div>
      <button class="btn btn-saffron" id="claimBtn" style="width:100%;margin-top:12px" onclick="submitClaimMember()">Link My Record</button>
    </div>`;
}

async function submitClaimMember() {
  const identifier = document.getElementById('claimIdentifier').value.trim();
  const password   = document.getElementById('claimPassword').value;
  const errEl      = document.getElementById('claimError');
  const btn        = document.getElementById('claimBtn');
  const u          = getCurrentUser();

  errEl.style.display = 'none';
  if (!identifier || !password) {
    errEl.textContent = 'Please enter both your UID/Branch ID and your password.';
    errEl.style.display = 'block';
    return;
  }

  setButtonLoading(btn, true, 'Linking…');
  try {
    const res  = await fetch('/api/auth/claim-member', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: u.username, password, memberIdentifier: identifier })
    });
    const data = await res.json();
    if (data.ok) {
      const updated = { ...u, memberId: data.user.member_id, memberUid: data.user.member_uid };
      sessionStorage.setItem('currentUser', JSON.stringify(updated));
      localStorage.setItem('currentUser',   JSON.stringify(updated));
      showToast('Record linked successfully', 'success');
      window.location.reload();
    } else {
      setButtonLoading(btn, false);
      errEl.textContent = data.error || 'Could not link your record.';
      errEl.style.display = 'block';
    }
  } catch {
    setButtonLoading(btn, false);
    errEl.textContent = 'Server error. Please try again.';
    errEl.style.display = 'block';
  }
}

function renderMembers() {
  const container = document.getElementById('membersContent');
  if (!isAdmin()) {
    const u = getCurrentUser();
    const m = MEMBERS.find(x => x.uid === u?.memberUid);
    if (m) {
      renderSelfProfileInline(m);
    } else {
      renderClaimMemberPrompt(container);
    }
    return;
  }
  // ── Admin: Tab switcher ──
  container.innerHTML = `
    <div class="section-tabs">
      <button class="section-tab-btn ${membersActiveTab === 'members' ? 'active' : ''}"
              onclick="switchMembersTab('members')">Members</button>
      <button class="section-tab-btn ${membersActiveTab === 'superhumane' ? 'active' : ''}"
              onclick="switchMembersTab('superhumane')">Superhumane (Sant-Su)</button>
      ${isSuperAdmin() ? `<button class="section-tab-btn ${membersActiveTab === 'edit-log' ? 'active' : ''}"
              onclick="switchMembersTab('edit-log')">Profile Updates</button>` : ''}
      ${isSuperAdmin() ? `<button class="section-tab-btn ${membersActiveTab === 'admin-log' ? 'active' : ''}"
              onclick="switchMembersTab('admin-log')">Admin Edits</button>` : ''}
    </div>
    <div id="membersTabContent"></div>
  `;
  if (membersActiveTab === 'members') {
    _renderMembersListTab();
  } else if (membersActiveTab === 'edit-log') {
    renderMemberEditLogTab();
  } else if (membersActiveTab === 'admin-log') {
    renderAdminEditLogTab();
  } else {
    renderSuperhumaneAdminTab();
  }
}

function switchMembersTab(tab) {
  membersActiveTab = tab;
  renderMembers();
}

async function renderMemberEditLogTab() {
  const tabContent = document.getElementById('membersTabContent');
  if (!tabContent) return;
  tabContent.innerHTML = '<div style="padding:40px;text-align:center;color:var(--txt-muted)">Loading…</div>';
  try {
    const rows = await apiGet('/api/members/edit-log?limit=200');
    if (!rows.length) {
      tabContent.innerHTML = '<div class="card" style="padding:var(--sp-xl);text-align:center;color:var(--txt-muted)">No profile updates recorded yet.</div>';
      return;
    }
    const fmt = iso => {
      const d = new Date(iso);
      return isNaN(d) ? iso : d.toLocaleString('en-IN', { day:'2-digit', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit' });
    };
    tabContent.innerHTML = `
      <div class="table-wrap">
        <div class="table-toolbar">
          <div>
            <span class="table-title">Profile Updates</span>
            <span class="table-count">${rows.length} update${rows.length !== 1 ? 's' : ''}</span>
          </div>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th><th>Name</th><th>UID</th><th>Edited By</th><th>Updated On</th><th>Fields Changed</th>
              </tr>
            </thead>
            <tbody>
              ${rows.map((r, i) => {
                const isChild = r.record_type === 'child';
                const open = isChild ? 'viewSuperhumaneQuick' : 'editMember';
                return `
                <tr>
                  <td style="color:var(--txt-muted);font-size:0.82rem">${i + 1}</td>
                  <td><a href="#" onclick="${open}(this.dataset.uid);return false;" data-uid="${esc(r.member_uid)}" style="font-weight:600">${esc(r.member_name || '—')}</a>
                    ${isChild ? '<span class="badge" style="font-size:0.7rem;background:var(--clr-saffron);color:#fff;margin-left:4px">Sant-Su (by parent)</span>' : ''}</td>
                  <td><code style="font-size:0.78rem">${esc(r.member_uid)}</code></td>
                  <td style="font-size:0.82rem">${esc(r.edited_by || '—')}</td>
                  <td style="font-size:0.82rem;white-space:nowrap">${fmt(r.edited_at)}</td>
                  <td style="font-size:0.82rem;color:var(--txt-muted)">${esc(r.fields_changed || '—')}</td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      </div>`;
  } catch (e) {
    tabContent.innerHTML = `<div class="card" style="padding:var(--sp-xl);text-align:center;color:var(--clr-red)">${e.message}</div>`;
  }
}

async function renderAdminEditLogTab() {
  const tabContent = document.getElementById('membersTabContent');
  if (!tabContent) return;
  tabContent.innerHTML = '<div style="padding:40px;text-align:center;color:var(--txt-muted)">Loading…</div>';
  try {
    const rows = await apiGet('/api/members/admin-edit-log?limit=300');
    if (!rows.length) {
      tabContent.innerHTML = '<div class="card" style="padding:var(--sp-xl);text-align:center;color:var(--txt-muted)">No admin edits recorded yet.</div>';
      return;
    }
    const fmt = iso => {
      const d = new Date(iso);
      return isNaN(d) ? iso : d.toLocaleString('en-IN', { day:'2-digit', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit' });
    };
    const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    tabContent.innerHTML = `
      <div class="table-wrap">
        <div class="table-toolbar">
          <div>
            <span class="table-title">Admin Edits</span>
            <span class="table-count">${rows.length} edit${rows.length !== 1 ? 's' : ''}</span>
          </div>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th><th>Admin</th><th>Member</th><th>UID</th><th>Edited On</th><th>Fields Changed</th>
              </tr>
            </thead>
            <tbody>
              ${rows.map((r, i) => `
                <tr>
                  <td style="color:var(--txt-muted);font-size:0.82rem">${i + 1}</td>
                  <td style="font-weight:600">${esc(r.admin_name || r.admin_username || '—')}</td>
                  <td><a href="#" onclick="editMember(this.dataset.uid);return false;" data-uid="${esc(r.member_uid)}" style="font-weight:600">${esc(r.member_name) || '—'}</a></td>
                  <td><code style="font-size:0.78rem">${esc(r.member_uid)}</code></td>
                  <td style="font-size:0.82rem;white-space:nowrap">${fmt(r.edited_at)}</td>
                  <td style="font-size:0.82rem;color:var(--txt-muted)">${esc(r.fields_changed) || '—'}</td>
                </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </div>`;
  } catch (e) {
    tabContent.innerHTML = `<div class="card" style="padding:var(--sp-xl);text-align:center;color:var(--clr-red)">${e.message}</div>`;
  }
}

function _renderMembersListTab() {
  const tabContent = document.getElementById('membersTabContent');
  if (!tabContent) return;
  tabContent.innerHTML = `
    <!-- Upload Card -->
    <div class="card" style="padding:var(--sp-lg);display:flex;align-items:center;gap:var(--sp-lg);flex-wrap:wrap;margin-bottom:var(--sp-xl)">
      <div style="flex:1;min-width:200px">
        <div style="font-weight:600;font-size:1rem;margin-bottom:4px">Upload Members Excel / CSV</div>
        <div class="text-muted" style="font-size:0.85em">
          Accepts <code>.xlsx</code>, <code>.xlsm</code>, or <code>.csv</code>. <strong>Multi-sheet supported</strong> — will auto-import from all sheets with member data (FormA, Jigyasus, etc.). Required: UID column.
        </div>
        <div id="membersUploadStatus" style="margin-top:8px;font-size:0.85em"></div>
        <div id="membersProgressWrap" style="display:none;margin-top:10px">
          <div style="display:flex;justify-content:space-between;font-size:0.78em;color:var(--txt-muted);margin-bottom:4px">
            <span id="membersProgressLabel">Uploading…</span>
            <span id="membersProgressPct">0%</span>
          </div>
          <div style="height:8px;background:var(--border);border-radius:99px;overflow:hidden">
            <div id="membersProgressBar" style="height:100%;width:0%;background:var(--clr-saffron);border-radius:99px;transition:width 0.2s"></div>
          </div>
        </div>
      </div>
      ${canWrite() ? `<label class="btn btn-primary" style="cursor:pointer;white-space:nowrap">
        ↑ Upload Excel / CSV
        <input type="file" accept=".csv,.xlsx,.xlsm,.xls" style="display:none" onchange="handleMembersUpload(event)">
      </label>` : '<span class="text-muted" style="font-size:0.85em">View-only access — contact a Super Admin to upload.</span>'}
    </div>

    <!-- Filter Bar -->
    <div class="filters-bar">
      <div class="filter-group">
        <label>Search by Name</label>
        <input type="text" id="filterName" placeholder="Enter name…" oninput="filterMembers()" />
      </div>
      <div class="filter-group">
        <label>Search by Mobile</label>
        <input type="text" id="filterMobile" placeholder="Enter mobile…" oninput="filterMembers()" />
      </div>  
      <div class="filter-group">
        <label>Member Type</label>
        <select id="filterType" onchange="filterMembers()">
          <option value="">All Member Types</option>
          ${BSL_SERIES.map(([v, label]) => `<option value="${v}">${label}</option>`).join('')}
        </select>
      </div>
      <div class="filter-group">
        <label>Zone</label>
        <select id="filterZone" onchange="filterMembers()">
          <option value="">All Zones</option>
          ${[...new Set(MEMBERS.map(m => m.zone).filter(Boolean))].sort().map(z => `<option value="${z}">${z}</option>`).join('')}
        </select>
      </div>
      <div class="filter-group">
        <label>Pincode</label>
        <input type="text" id="filterPincode" placeholder="e.g. 110001…" oninput="filterMembers()" />
      </div>
      <div class="filter-group filter-reset">
        <button class="btn btn-outline btn-sm" onclick="clearMemberFilters()">✕ Reset</button>
      </div>
    </div>

    <!-- Members Table -->
    <div class="table-wrap" style="margin-top:var(--sp-lg);">
      <div class="table-toolbar">
        <div>
          <span class="table-title">Members List</span>
          <span class="table-count" id="memberCount">0</span>
        </div>
        <div class="table-actions">
          ${canWrite() ? '<button class="toolbar-btn toolbar-btn-saffron" onclick="openAddMemberModal()">+ Add Member</button>' : ''}
          ${isSuperAdmin() ? '<button class="toolbar-btn" onclick="getFormA()">Get Form A</button>' : ''}
          <button class="toolbar-btn" onclick="exportMembers()">↓ Export</button>
        </div>
      </div>
      <div class="table-scroll" style="overflow-x:auto;">
        <table style="min-width:11000px;">
          <thead>
            <tr>
              <th style="min-width:52px;position:sticky;left:0;z-index:2;background:#f8faff">Actions</th>
              <th style="min-width:40px">SL</th>
              <th style="min-width:160px">UID</th>
              <th style="min-width:60px">BSL</th>
              <th style="min-width:180px">Name</th>
              <th style="min-width:105px">Date of Birth</th>
              <th style="min-width:125px">Date of Reg. (Jigyasu)</th>
              <th style="min-width:115px">Date of 1st Init.</th>
              <th style="min-width:115px">Date of 2nd Init.</th>
              <th style="min-width:70px">SN/EXT</th>
              <th style="min-width:80px">Ashram</th>
              <th style="min-width:120px">Branch ID Card</th>
              <th style="min-width:120px">City</th>
              <th style="min-width:100px">State</th>
              <th style="min-width:80px">Pincode</th>
              <th style="min-width:80px">Country</th>
              <th style="min-width:120px">Mobile-1</th>
              <th style="min-width:120px">Mobile-2</th>
              <th style="min-width:90px">Landline</th>
              <th style="min-width:100px">Office Phone</th>
              <th style="min-width:180px">Email-1</th>
              <th style="min-width:180px">Email-2</th>
              <th style="min-width:70px">Blood Grp</th>
              <th style="min-width:130px">Caste</th>
              <th style="min-width:90px">Nationality</th>
              <th style="min-width:160px">Qualification</th>
              <th style="min-width:160px">Occupation</th>
              <th style="min-width:160px">Designation</th>
              <th style="min-width:180px">Organization</th>
              <th style="min-width:150px">Profession</th>
              <th style="min-width:90px">Prof. Code</th>
              <th style="min-width:100px">Comm. Grid Code</th>
              <th style="min-width:200px">Address Line 1</th>
              <th style="min-width:180px">Address Line 2</th>
              <th style="min-width:180px">Address Line 3</th>
              <th style="min-width:60px">Mahila Association</th>
              <th style="min-width:60px">Youth</th>
              <th style="min-width:75px">Assoc Youth</th>
              <th style="min-width:75px">Jr Pre-Init</th>
              <th style="min-width:75px">Sr Pre-Init</th>
              <th style="min-width:50px">CRC</th>
              <th style="min-width:50px">CCA</th>
              <th style="min-width:65px">Sant-Su</th>
              <th style="min-width:90px">Nee First</th>
              <th style="min-width:90px">Nee Middle</th>
              <th style="min-width:90px">Nee Last</th>
              <th style="min-width:60px">Father Title</th>
              <th style="min-width:110px">Father First Name</th>
              <th style="min-width:110px">Father Mid. Name</th>
              <th style="min-width:110px">Father Last Name</th>
              <th style="min-width:130px">Father Branch</th>
              <th style="min-width:80px">Father BSL</th>
              <th style="min-width:140px">Father UID</th>
              <th style="min-width:100px">Father DOI</th>
              <th style="min-width:110px">Father Phone</th>
              <th style="min-width:100px">Father City</th>
              <th style="min-width:90px">Father State</th>
              <th style="min-width:60px">Mother Title</th>
              <th style="min-width:110px">Mother First Name</th>
              <th style="min-width:110px">Mother Mid. Name</th>
              <th style="min-width:110px">Mother Last Name</th>
              <th style="min-width:130px">Mother Branch</th>
              <th style="min-width:80px">Mother BSL</th>
              <th style="min-width:140px">Mother UID</th>
              <th style="min-width:100px">Mother DOI</th>
              <th style="min-width:110px">Mother Phone</th>
              <th style="min-width:100px">Mother City</th>
              <th style="min-width:90px">Mother State</th>
              <th style="min-width:60px">Spouse Title</th>
              <th style="min-width:110px">Spouse First Name</th>
              <th style="min-width:110px">Spouse Mid. Name</th>
              <th style="min-width:110px">Spouse Last Name</th>
              <th style="min-width:130px">Spouse Branch</th>
              <th style="min-width:80px">Spouse BSL</th>
              <th style="min-width:140px">Spouse UID</th>
              <th style="min-width:100px">Spouse DOI</th>
              <th style="min-width:110px">Spouse Phone</th>
              <th style="min-width:100px">Spouse City</th>
              <th style="min-width:90px">Spouse State</th>
              <th style="min-width:130px">Ref-1 Name</th>
              <th style="min-width:180px">Ref-1 Address</th>
              <th style="min-width:160px">Ref-1 Email</th>
              <th style="min-width:110px">Ref-1 Phone</th>
              <th style="min-width:130px">Ref-1 Branch</th>
              <th style="min-width:100px">Ref-1 Relation</th>
              <th style="min-width:130px">Ref-2 Name</th>
              <th style="min-width:180px">Ref-2 Address</th>
              <th style="min-width:160px">Ref-2 Email</th>
              <th style="min-width:110px">Ref-2 Phone</th>
              <th style="min-width:130px">Ref-2 Branch</th>
              <th style="min-width:100px">Ref-2 Relation</th>
              <th style="min-width:100px">DOR Youth</th>
              <th style="min-width:115px">DOI (New Init.)</th>
              <th style="min-width:105px">Transfer In</th>
              <th style="min-width:140px">Transfer From</th>
              <th style="min-width:105px">Transfer Out</th>
              <th style="min-width:140px">Transfer To</th>
              <th style="min-width:105px">Date of Expire</th>
              <th style="min-width:105px">Record Status</th>
              <th style="min-width:220px">Remark</th>
            </tr>
          </thead>
          <tbody id="membersTableBody"></tbody>
        </table>
      </div>
      <div class="pagination" id="membersPagination"></div>
    </div>
  `;
  filterMembers();
}

function renderSuperhumaneAdminTab() {
  const tabContent = document.getElementById('membersTabContent');
  if (!tabContent) return;
  tabContent.innerHTML = '<div style="padding:40px;text-align:center;color:var(--txt-muted);">Loading Superhumane records…</div>';

  fetch('/api/all-superhumane')
    .then(r => r.json())
    .then(data => {
      if (!data.ok) {
        tabContent.innerHTML = `<div class="alert alert-error">${data.error || 'Failed to load.'}</div>`;
        return;
      }
      superhumaneAllData = data.children || [];
      superhumanePage = 1;
      tabContent.innerHTML = `
        <!-- Upload Card -->
        <div class="card" style="padding:var(--sp-lg);display:flex;align-items:center;gap:var(--sp-lg);flex-wrap:wrap;margin-bottom:var(--sp-xl)">
          <div style="flex:1;min-width:200px">
            <div style="font-weight:600;font-size:1rem;margin-bottom:4px">Upload Superhumane (Sant-Su) Excel / CSV</div>
            <div class="text-muted" style="font-size:0.85em">
              Accepts <code>.xlsx</code>, <code>.xlsm</code>, or <code>.csv</code>. Auto-detects Superhumane sheet. Required: UID column.
            </div>
            <div id="shUploadStatus" style="margin-top:8px;font-size:0.85em"></div>
            <div id="shProgressWrap" style="display:none;margin-top:10px">
              <div style="display:flex;justify-content:space-between;font-size:0.78em;color:var(--txt-muted);margin-bottom:4px">
                <span id="shProgressLabel">Uploading…</span>
                <span id="shProgressPct">0%</span>
              </div>
              <div style="height:8px;background:var(--border);border-radius:99px;overflow:hidden">
                <div id="shProgressBar" style="height:100%;width:0%;background:var(--clr-saffron);border-radius:99px;transition:width 0.2s"></div>
              </div>
            </div>
          </div>
          ${canWrite() ? `<label class="btn btn-primary" style="cursor:pointer;white-space:nowrap">
            ↑ Upload Excel / CSV
            <input type="file" accept=".csv,.xlsx,.xlsm,.xls" style="display:none" onchange="handleSuperhumaneUpload(event)">
          </label>` : '<span class="text-muted" style="font-size:0.85em">View-only access.</span>'}
        </div>

        <!-- SantSu Filter Bar -->
        <div class="filters-bar">
          <div class="filter-group">
            <label>Search by Name</label>
            <input type="text" id="shFilterName" placeholder="Enter name…" oninput="filterSuperhumane()" />
          </div>
          <div class="filter-group">
            <label>Search by UID</label>
            <input type="text" id="shFilterUid" placeholder="Enter UID…" oninput="filterSuperhumane()" />
          </div>
          <div class="filter-group">
            <label>Status</label>
            <select id="shFilterStatus" onchange="filterSuperhumane()">
              <option value="">All</option>
              <option value="active">Active</option>
              <option value="exited">Exited</option>
            </select>
          </div>
          <div class="filter-group filter-reset">
            <button class="btn btn-outline btn-sm" onclick="clearSuperhumaneFilters()">✕ Reset</button>
          </div>
        </div>

        <!-- SantSu Table -->
        <div class="table-wrap" style="margin-top:var(--sp-lg);">
          <div class="table-toolbar">
            <div>
              <span class="table-title">Superhumane (Sant-Su)</span>
              <span class="table-count" id="shCount">0</span>
            </div>
            <div class="table-actions">
              ${canWrite() ? '<button class="toolbar-btn toolbar-btn-saffron" onclick="openAddSuperhumaneModal()">+ Add</button>' : ''}
              <button class="toolbar-btn" onclick="exportSuperhumane()">↓ Export</button>
            </div>
          </div>
          <div class="table-scroll" style="overflow-x:auto;">
            <table style="min-width:2400px;">
              <thead>
                <tr>
                  <th style="min-width:52px;position:sticky;left:0;z-index:2;background:#f8faff">Actions</th>
                  <th style="min-width:40px">S.No</th>
                  <th style="min-width:160px">UID</th>
                  <th style="min-width:180px">Name</th>
                  <th style="min-width:70px">Gender</th>
                  <th style="min-width:105px">Date of Birth</th>
                  <th style="min-width:80px">Phase</th>
                  <th style="min-width:140px">Branch</th>
                  <th style="min-width:120px">Member Type</th>
                  <th style="min-width:60px">BSL</th>
                  <th style="min-width:110px">Form Check</th>
                  <th style="min-width:90px">UID Check</th>
                  <th style="min-width:105px">Scheme Entry</th>
                  <th style="min-width:105px">Scheme Exit</th>
                  <th style="min-width:70px">Status</th>
                  <th style="min-width:200px">Address</th>
                  <th style="min-width:160px">Father Full Name</th>
                  <th style="min-width:140px">Father UID</th>
                  <th style="min-width:110px">Father Contact</th>
                  <th style="min-width:105px">Father DOI</th>
                  <th style="min-width:160px">Mother Name</th>
                  <th style="min-width:140px">Mother UID</th>
                  <th style="min-width:110px">Mother Contact</th>
                  <th style="min-width:105px">Mother DOI</th>
                  <th style="min-width:160px">Grandfather Name</th>
                  <th style="min-width:140px">Grandfather UID</th>
                  <th style="min-width:110px">Grandfather Contact</th>
                  <th style="min-width:160px">Grandmother Name</th>
                  <th style="min-width:140px">Grandmother UID</th>
                  <th style="min-width:110px">Grandmother Contact</th>
                  <th style="min-width:200px">Comments</th>
                </tr>
              </thead>
              <tbody id="shTableBody"></tbody>
            </table>
          </div>
          <div class="pagination" id="shPagination"></div>
        </div>
      `;
      filterSuperhumane();
    })
    .catch(err => {
      tabContent.innerHTML = `<div class="alert alert-error">Network error: ${err.message}</div>`;
    });
}

function filterSuperhumane() {
  const name   = (document.getElementById('shFilterName')?.value   || '').toLowerCase();
  const uid    = (document.getElementById('shFilterUid')?.value    || '').toLowerCase();
  const status = (document.getElementById('shFilterStatus')?.value || '');

  superhumaneFiltered = superhumaneAllData.filter(c => {
    if (name   && !(c.name || '').toLowerCase().includes(name))         return false;
    if (uid    && !(c.uid  || '').toLowerCase().includes(uid))          return false;
    if (status === 'active' && c.date_exit_scheme)                      return false;
    if (status === 'exited' && !c.date_exit_scheme)                     return false;
    return true;
  });

  superhumanePage = 1;
  renderSuperhumaneTable();
}

function clearSuperhumaneFilters() {
  ['shFilterName', 'shFilterUid', 'shFilterStatus'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  filterSuperhumane();
}

function renderSuperhumaneTable() {
  const tbody   = document.getElementById('shTableBody');
  const countEl = document.getElementById('shCount');
  if (!tbody) return;

  const total = superhumaneFiltered.length;
  if (countEl) countEl.textContent = total + ' records';

  const start = (superhumanePage - 1) * SH_PER_PAGE;
  const slice = superhumaneFiltered.slice(start, start + SH_PER_PAGE);

  if (!slice.length) {
    tbody.innerHTML = `<tr><td colspan="31" style="padding:32px;text-align:center;color:var(--txt-muted);">No records match your filters.</td></tr>`;
    renderSuperhumanePagination(total);
    return;
  }

  const fmt = d => d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—';
  const sh  = x => (x != null && x !== '') ? String(x).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;') : '—';

  tbody.innerHTML = slice.map(c => {
    const statusBadge = c.date_exit_scheme
      ? '<span class="badge badge-gray">Exited</span>'
      : '<span class="badge badge-success">Active</span>';
    const exitItem = canWrite()
      ? (c.date_exit_scheme
          ? `<button class="act-item act-warn" onclick="toggleSuperhumaneStatus('${c.uid}');closeActMenus()">\u2191 Reactivate</button>`
          : `<button class="act-item act-delete" onclick="toggleSuperhumaneStatus('${c.uid}');closeActMenus()">\u2298 Deactivate</button>`)
      : '';
    return `<tr${c.date_exit_scheme ? ' style="opacity:0.55;filter:grayscale(0.5)"' : ''}>
      <td style="position:sticky;left:0;z-index:1;background:var(--bg-card);white-space:nowrap">
        <div class="act-menu" onclick="event.stopPropagation()">
          <button class="act-trigger" onclick="toggleActMenu(this)" title="Actions">⋮</button>
          <div class="act-dropdown">
            <button class="act-item act-view" onclick="viewSuperhumane('${c.uid}');closeActMenus()">\ud83d\udc41 View</button>
            ${canWrite() ? `<button class="act-item act-edit" onclick="editSuperhumane('${c.uid}');closeActMenus()">Edit</button>` : ''}
            ${exitItem}
          </div>
        </div>
      </td>
      <td>${sh(c.sno)}</td>
      <td><code style="font-size:0.78rem;color:var(--clr-navy-mid)">${sh(c.uid)}</code></td>
      <td><strong>${sh(c.name)}</strong></td>
      <td>${c.gender === 'M' ? 'Male' : c.gender === 'F' ? 'Female' : sh(c.gender)}</td>
      <td>${fmt(c.date_of_birth)}</td>
      <td>${sh(c.phase)}</td>
      <td style="font-size:0.82rem">${sh(c.branch)}</td>
      <td>${sh(c.member_type)}</td>
      <td>${sh(c.bsl)}</td>
      <td style="font-size:0.82rem">${sh(c.form_check)}</td>
      <td>${sh(c.uid_check)}</td>
      <td>${fmt(c.date_entry_scheme)}</td>
      <td>${c.date_exit_scheme ? fmt(c.date_exit_scheme) : '—'}</td>
      <td>${statusBadge}</td>
      <td style="font-size:0.82rem">${sh(c.address)}</td>
      <td>${sh(c.father_name)}</td>
      <td><code style="font-size:0.78rem">${sh(c.father_uid)}</code></td>
      <td>${sh(c.father_contact)}</td>
      <td>${fmt(c.father_doi)}</td>
      <td>${sh(c.mother_name)}</td>
      <td><code style="font-size:0.78rem">${sh(c.mother_uid)}</code></td>
      <td>${sh(c.mother_contact)}</td>
      <td>${fmt(c.mother_doi)}</td>
      <td>${sh(c.grandfather_name)}</td>
      <td><code style="font-size:0.78rem">${sh(c.grandfather_uid)}</code></td>
      <td>${sh(c.grandfather_contact)}</td>
      <td>${sh(c.grandmother_name)}</td>
      <td><code style="font-size:0.78rem">${sh(c.grandmother_uid)}</code></td>
      <td>${sh(c.grandmother_contact)}</td>
      <td style="font-size:0.82rem">${sh(c.comments)}</td>
    </tr>`;
  }).join('');

  renderSuperhumanePagination(total);
}

function renderSuperhumanePagination(total) {
  const el = document.getElementById('shPagination');
  if (!el) return;
  const pages = Math.ceil(total / SH_PER_PAGE);
  if (pages <= 1) { el.innerHTML = ''; return; }

  const p = superhumanePage;
  const btn = (i, label, cls='') =>
    `<button class="page-btn ${cls}" onclick="gotoSuperhumanePage(${i})">${label}</button>`;
  const disabled = (label, cls='') =>
    `<button class="page-btn ${cls}" disabled>${label}</button>`;

  let html = '';
  html += p === 1 ? disabled('‹ Prev') : btn(p - 1, '‹ Prev');

  const WINDOW = 2;
  const showFirst = p > WINDOW + 2;
  const showLast  = p < pages - WINDOW - 1;
  if (showFirst) { html += btn(1, '1'); html += disabled('…'); }

  const lo = Math.max(1, p - WINDOW);
  const hi = Math.min(pages, p + WINDOW);
  for (let i = lo; i <= hi; i++) html += btn(i, i, i === p ? 'active' : '');

  if (showLast) { html += disabled('…'); html += btn(pages, pages); }
  html += p === pages ? disabled('Next ›') : btn(p + 1, 'Next ›');
  html += `<span style="margin-left:12px;font-size:0.8rem;color:var(--txt-muted);align-self:center">Page ${p} of ${pages} &nbsp;|&nbsp; ${total} records</span>`;

  el.innerHTML = html;
}

function gotoSuperhumanePage(page) {
  const pages = Math.ceil(superhumaneFiltered.length / SH_PER_PAGE);
  if (page < 1 || page > pages) return;
  superhumanePage = page;
  renderSuperhumaneTable();
}

function exportSuperhumane() {
  const esc = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const fmt = d => d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '';

  const COLS = [
    ['S.No',              c => c.sno],
    ['UID',               c => c.uid],
    ['Name',              c => c.name],
    ['Gender',            c => c.gender === 'M' ? 'Male' : c.gender === 'F' ? 'Female' : (c.gender || '')],
    ['Date of Birth',     c => fmt(c.date_of_birth)],
    ['Phase',             c => c.phase],
    ['Branch',            c => c.branch],
    ['Member Type',       c => c.member_type],
    ['BSL',               c => c.bsl],
    ['Form Check',        c => c.form_check],
    ['UID Check',         c => c.uid_check],
    ['Scheme Entry',      c => fmt(c.date_entry_scheme)],
    ['Scheme Exit',       c => fmt(c.date_exit_scheme)],
    ['Status',            c => c.date_exit_scheme ? 'Exited' : 'Active'],
    ['Address',           c => c.address],
    ['Father Full Name',  c => c.father_name],
    ['Father UID',        c => c.father_uid],
    ['Father Contact',    c => c.father_contact],
    ['Father DOI',        c => fmt(c.father_doi)],
    ['Mother Name',       c => c.mother_name],
    ['Mother UID',        c => c.mother_uid],
    ['Mother Contact',    c => c.mother_contact],
    ['Mother DOI',        c => fmt(c.mother_doi)],
    ['Grandfather Name',  c => c.grandfather_name],
    ['Grandfather UID',   c => c.grandfather_uid],
    ['Grandfather Cont.', c => c.grandfather_contact],
    ['Grandmother Name',  c => c.grandmother_name],
    ['Grandmother UID',   c => c.grandmother_uid],
    ['Grandmother Cont.', c => c.grandmother_contact],
    ['Comments',          c => c.comments],
  ];

  const header = COLS.map(([h]) => esc(h)).join(',');
  const rows   = superhumaneFiltered.map(c => COLS.map(([, fn]) => esc(fn(c))).join(','));
  const csv    = [header, ...rows].join('\r\n');
  const blob   = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8;' });
  const url    = URL.createObjectURL(blob);
  const a      = document.createElement('a');
  a.href = url; a.download = 'superhumane_export.csv'; a.click();
  URL.revokeObjectURL(url);
}

/* ── Superhumane: reload cache + re-filter ─── */
async function reloadSuperhumane() {
  const r    = await fetch('/api/all-superhumane');
  const data = await r.json();
  if (data.ok) superhumaneAllData = data.children || [];
  filterSuperhumane();
}

/* ── Superhumane: View modal ─────────────── */
function viewSuperhumane(uid) {
  const c = superhumaneAllData.find(x => x.uid === uid);
  if (!c) return;
  const fmt = d => d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—';
  const sh  = x => (x != null && x !== '') ? String(x).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;') : '—';
  const rf  = (label, val) => `<div><span style="color:var(--txt-muted);font-size:0.76rem;">${label}</span><br><strong style="font-size:0.88rem;">${sh(val)}</strong></div>`;
  const rfd = (label, val) => `<div><span style="color:var(--txt-muted);font-size:0.76rem;">${label}</span><br><strong style="font-size:0.88rem;">${fmt(val)}</strong></div>`;
  const sec = t => `<div style="grid-column:1/-1;font-weight:700;font-size:0.73rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin-top:10px;padding-top:8px;border-top:1px solid var(--border);">${t}</div>`;
  const statusBadge = c.date_exit_scheme
    ? '<span class="badge badge-gray">Exited Scheme</span>'
    : '<span class="badge badge-success">Active</span>';

  openModal(`
    <div class="modal-header">
      <h3>Superhumane Record</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:16px;flex-wrap:wrap;">
      <div style="width:48px;height:48px;border-radius:50%;background:var(--clr-saffron);color:#fff;display:flex;align-items:center;justify-content:center;font-size:1.4rem;font-weight:700;flex-shrink:0;">${(c.name||'?').charAt(0).toUpperCase()}</div>
      <div>
        <div style="font-size:1.05rem;font-weight:700;">${sh(c.name)}</div>
        <div style="font-size:0.8rem;color:var(--txt-muted);">UID: <code>${sh(c.uid)}</code> &nbsp;|&nbsp; ${sh(c.member_type)} &nbsp;|&nbsp; ${statusBadge}</div>
      </div>
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px 16px;font-size:0.84rem;">
      ${sec('Identity')}
      ${rf('UID', c.uid)}  ${rf('BSL', c.bsl)}  ${rf('Phase', c.phase)}  ${rf('Branch', c.branch)}
      ${rf('Gender', c.gender === 'M' ? 'Male' : c.gender === 'F' ? 'Female' : c.gender)}
      ${rf('Member Type', c.member_type)}  ${rf('UID Check', c.uid_check)}  ${rf('Form Check', c.form_check)}
      ${sec('Dates')}
      ${rfd('Date of Birth', c.date_of_birth)}  ${rfd('Scheme Entry', c.date_entry_scheme)}  ${rfd('Scheme Exit', c.date_exit_scheme)}
      ${sec('Address / Comments')}
      ${rf('Address', c.address)}  ${rf('Comments', c.comments)}
      ${sec('Father')}
      ${rf('Name', c.father_name)}  ${rf('UID', c.father_uid)}  ${rf('Contact', c.father_contact)}  ${rfd('DOI', c.father_doi)}
      ${sec('Mother')}
      ${rf('Name', c.mother_name)}  ${rf('UID', c.mother_uid)}  ${rf('Contact', c.mother_contact)}  ${rfd('DOI', c.mother_doi)}
      ${(c.grandfather_name||c.grandfather_uid) ? sec('Grandfather') : ''}
      ${rf('Name', c.grandfather_name)}  ${rf('UID', c.grandfather_uid)}  ${rf('Contact', c.grandfather_contact)}
      ${(c.grandmother_name||c.grandmother_uid) ? sec('Grandmother') : ''}
      ${rf('Name', c.grandmother_name)}  ${rf('UID', c.grandmother_uid)}  ${rf('Contact', c.grandmother_contact)}
    </div>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end;flex-wrap:wrap;">
      ${canWrite() ? `<button class="btn btn-outline" onclick="closeForcedModal();editSuperhumane('${uid}')">Edit</button>` : ''}
      <button class="btn btn-outline" onclick="closeForcedModal()">Close</button>
    </div>
  `, true);
}

/* ── Superhumane: Edit modal ─────────────── */
function editSuperhumane(uid) {
  const c = superhumaneAllData.find(x => x.uid === uid);
  if (!c) return;
  const dv = (k, fallback='') => (c[k] != null && c[k] !== '') ? c[k] : fallback;
  const dateVal = k => c[k] ? c[k].slice(0, 10) : '';
  const fi = (id, label, val, type='text') =>
    `<div class="form-field"><label>${label}</label><input id="${id}" type="${type}" value="${String(val||'').replace(/"/g,'&quot;')}" /></div>`;
  const sel = (id, label, val, opts) =>
    `<div class="form-field"><label>${label}</label><select id="${id}">${opts.map(o => `<option value="${o}"${o===val?' selected':''}>${o||'—'}</option>`).join('')}</select></div>`;

  openModal(`
    <div class="modal-header">
      <h3>Edit Superhumane — ${String(c.name||'').replace(/</g,'&lt;')}</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      ${fi('she_name',        'Name *',         dv('name'))}
      ${fi('she_uid',         'UID *',           dv('uid'))}
      ${fi('she_bsl',         'BSL',             dv('bsl'))}
      ${fi('she_member_type', 'Member Type',     dv('member_type'))}
      ${sel('she_gender',     'Gender',          dv('gender'), ['','M','F'])}
      ${fi('she_phase',       'Phase',           dv('phase'))}
      ${fi('she_branch',      'Branch',          dv('branch'))}
      ${fi('she_dob',         'Date of Birth',   dateVal('date_of_birth'), 'date')}
      ${fi('she_form_check',  'Form Check',      dv('form_check'))}
      ${fi('she_uid_check',   'UID Check',       dv('uid_check'))}
      ${fi('she_date_entry',  'Scheme Entry',    dateVal('date_entry_scheme'), 'date')}
      ${fi('she_date_exit',   'Scheme Exit',     dateVal('date_exit_scheme'), 'date')}
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);margin-top:var(--sp-md);">
      ${fi('she_address',     'Address',         dv('address'))}
      ${fi('she_comments',    'Comments',        dv('comments'))}
    </div>
    <div style="font-weight:600;font-size:0.8rem;text-transform:uppercase;letter-spacing:.05em;color:var(--txt-muted);margin:var(--sp-md) 0 var(--sp-sm);">Father</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      ${fi('she_father_name',    'Father Full Name',    dv('father_name'))}
      ${fi('she_father_uid',     'Father UID',     dv('father_uid'))}
      ${fi('she_father_contact', 'Father Contact', dv('father_contact'))}
      ${fi('she_father_doi',     'Father DOI',     dateVal('father_doi'), 'date')}
    </div>
    <div style="font-weight:600;font-size:0.8rem;text-transform:uppercase;letter-spacing:.05em;color:var(--txt-muted);margin:var(--sp-md) 0 var(--sp-sm);">Mother</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      ${fi('she_mother_name',    'Mother Name',    dv('mother_name'))}
      ${fi('she_mother_uid',     'Mother UID',     dv('mother_uid'))}
      ${fi('she_mother_contact', 'Mother Contact', dv('mother_contact'))}
      ${fi('she_mother_doi',     'Mother DOI',     dateVal('mother_doi'), 'date')}
    </div>
    <div style="font-weight:600;font-size:0.8rem;text-transform:uppercase;letter-spacing:.05em;color:var(--txt-muted);margin:var(--sp-md) 0 var(--sp-sm);">Grandparents</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      ${fi('she_gf_name',    'Grandfather Name',    dv('grandfather_name'))}
      ${fi('she_gf_uid',     'Grandfather UID',     dv('grandfather_uid'))}
      ${fi('she_gf_contact', 'Grandfather Contact', dv('grandfather_contact'))}
      ${fi('she_gm_name',    'Grandmother Name',    dv('grandmother_name'))}
      ${fi('she_gm_uid',     'Grandmother UID',     dv('grandmother_uid'))}
      ${fi('she_gm_contact', 'Grandmother Contact', dv('grandmother_contact'))}
    </div>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end;">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button id="shEditSaveBtn" class="btn btn-primary" onclick="saveSuperhumaneEdit('${uid}')">Save Changes</button>
    </div>
  `, true);
}

async function saveSuperhumaneEdit(uid) {
  const g = id => document.getElementById(id)?.value.trim() ?? '';
  const name = g('she_name');
  if (!name) { showToast('Name is required!', 'error'); return; }
  const btn = document.getElementById('shEditSaveBtn');
  setButtonLoading(btn, true, 'Saving…');
  try {
    await apiPut('/api/superhumane/' + uid, {
      name,
      member_type:         g('she_member_type'),
      gender:              g('she_gender'),
      bsl:                 g('she_bsl'),
      phase:               g('she_phase'),
      branch:              g('she_branch'),
      date_of_birth:       g('she_dob')         || null,
      form_check:          g('she_form_check'),
      uid_check:           g('she_uid_check'),
      address:             g('she_address'),
      comments:            g('she_comments'),
      father_name:         g('she_father_name'),
      father_uid:          g('she_father_uid'),
      father_contact:      g('she_father_contact'),
      father_doi:          g('she_father_doi')   || null,
      mother_name:         g('she_mother_name'),
      mother_uid:          g('she_mother_uid'),
      mother_contact:      g('she_mother_contact'),
      mother_doi:          g('she_mother_doi')   || null,
      grandfather_name:    g('she_gf_name'),
      grandfather_uid:     g('she_gf_uid'),
      grandfather_contact: g('she_gf_contact'),
      grandmother_name:    g('she_gm_name'),
      grandmother_uid:     g('she_gm_uid'),
      grandmother_contact: g('she_gm_contact'),
      date_entry_scheme:   g('she_date_entry')   || null,
      date_exit_scheme:    g('she_date_exit')    || null,
    });
    await reloadSuperhumane();
    closeForcedModal();
    showToast('Superhumane record updated!', 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

/* ── Superhumane: Toggle Deactivate status ─ */
function toggleSuperhumaneStatus(uid) {
  const c = superhumaneAllData.find(x => x.uid === uid);
  if (!c) return;
  const isExit = !c.date_exit_scheme; // true = about to exit, false = about to reactivate
  openModal(`
    <div class="modal-header">
      <h3>${isExit ? 'Deactivate' : 'Reactivate'}</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <p>${isExit ? 'Mark <strong>' + String(c.name||'').replace(/</g,'&lt;') + '</strong> as exited from the Sant-Su scheme?' : 'Reactivate <strong>' + String(c.name||'').replace(/</g,'&lt;') + '</strong> in the Sant-Su scheme?'}</p>
    <p style="font-size:0.85rem;color:var(--txt-muted);">${isExit ? 'Today\'s date will be recorded as the exit date.' : 'The exit date will be cleared.'}</p>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end;">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button id="shToggleBtn" class="btn ${isExit ? 'btn-danger' : 'btn-saffron'}"
              onclick="confirmToggleSuperhumane('${uid}', ${isExit})">${isExit ? 'Deactivate' : 'Reactivate'}</button>
    </div>
  `);
}

async function confirmToggleSuperhumane(uid, doExit) {
  const btn = document.getElementById('shToggleBtn');
  setButtonLoading(btn, true, doExit ? 'Exiting…' : 'Reactivating…');
  try {
    await apiPut('/api/superhumane/' + uid, { exit: doExit });
    await reloadSuperhumane();
    closeForcedModal();
    showToast(doExit ? 'Marked as exited from scheme.' : 'Reactivated!', doExit ? '' : 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

/* ── Superhumane: Add new record modal ───── */
function openAddSuperhumaneModal() {
  openModal(`
    <div class="modal-header">
      <h3>Add Superhumane Record</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      <div class="form-field"><label>UID *</label><input id="sha_uid" placeholder="Child's UID" /></div>
      <div class="form-field"><label>Name *</label><input id="sha_name" placeholder="Full Name" /></div>
      <div class="form-field"><label>Member Type</label><input id="sha_member_type" placeholder="e.g. Superhumane" /></div>
      <div class="form-field"><label>Gender</label>
        <select id="sha_gender"><option value="">—</option><option value="M">Male</option><option value="F">Female</option></select>
      </div>
      <div class="form-field"><label>BSL</label><input id="sha_bsl" type="number" /></div>
      <div class="form-field"><label>Phase</label><input id="sha_phase" /></div>
      <div class="form-field"><label>Branch</label><input id="sha_branch" /></div>
      <div class="form-field"><label>Date of Birth</label><input id="sha_dob" type="date" /></div>
      <div class="form-field"><label>Scheme Entry Date</label><input id="sha_entry" type="date" /></div>
      <div class="form-field"><label>Father UID</label><input id="sha_father_uid" placeholder="Father's member UID" /></div>
      <div class="form-field"><label>Father Full Name</label><input id="sha_father_name" /></div>
      <div class="form-field"><label>Father Contact</label><input id="sha_father_contact" /></div>
      <div class="form-field"><label>Mother UID</label><input id="sha_mother_uid" placeholder="Mother's member UID" /></div>
      <div class="form-field"><label>Mother Name</label><input id="sha_mother_name" /></div>
      <div class="form-field"><label>Mother Contact</label><input id="sha_mother_contact" /></div>
      <div class="form-field" style="grid-column:1/-1"><label>Address</label><input id="sha_address" /></div>
      <div class="form-field" style="grid-column:1/-1"><label>Comments</label><input id="sha_comments" /></div>
    </div>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end;">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button id="shAddSaveBtn" class="btn btn-saffron" onclick="saveNewSuperhumane()">Add Record</button>
    </div>
  `, true);
}

async function saveNewSuperhumane() {
  const g = id => document.getElementById(id)?.value.trim() ?? '';
  const uid  = g('sha_uid');
  const name = g('sha_name');
  if (!uid)  { showToast('UID is required!',  'error'); return; }
  if (!name) { showToast('Name is required!', 'error'); return; }
  const btn = document.getElementById('shAddSaveBtn');
  setButtonLoading(btn, true, 'Adding…');
  try {
    await apiPost('/api/superhumane', {
      uid, name,
      member_type:    g('sha_member_type'),
      gender:         g('sha_gender'),
      bsl:            g('sha_bsl') || null,
      phase:          g('sha_phase'),
      branch:         g('sha_branch'),
      date_of_birth:  g('sha_dob')          || null,
      date_entry_scheme: g('sha_entry')     || null,
      father_name:    g('sha_father_name'),
      father_uid:     g('sha_father_uid'),
      father_contact: g('sha_father_contact'),
      mother_name:    g('sha_mother_name'),
      mother_uid:     g('sha_mother_uid'),
      mother_contact: g('sha_mother_contact'),
      address:        g('sha_address'),
      comments:       g('sha_comments'),
    });
    await reloadSuperhumane();
    closeForcedModal();
    showToast('Superhumane record added!', 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

function filterMembers() {
  const name    = (document.getElementById('filterName')?.value    || '').toLowerCase();
  const mobile  = (document.getElementById('filterMobile')?.value  || '');
  const type    = (document.getElementById('filterType')?.value    || '');
  const zone    = (document.getElementById('filterZone')?.value    || '');
  const pincode = (document.getElementById('filterPincode')?.value || '').trim();

  membersData = MEMBERS.filter(m => {
    if (name) {
      const words = name.split(/\s+/).filter(Boolean);
      const mn = (m.name || '').toLowerCase();
      if (!words.every(w => mn.includes(w))) return false;
    }
    if (mobile  && !(m.mobile  || '').includes(mobile))               return false;
    if (type    && bslSeriesOf(m) !== type)                            return false;
    if (zone    && (m.zone    || '') !== zone)                         return false;
    if (pincode && !(m.pincode || '').includes(pincode))               return false;
    return true;
  }).sort((a, b) => (a.name || '').localeCompare(b.name || '', undefined, { sensitivity: 'base' }));
  membersData.forEach((m, i) => { m.sl = i + 1; });

  membersPage = 1;
  renderMembersTable();
}

function clearMemberFilters() {
  ['filterName', 'filterMobile', 'filterType', 'filterZone', 'filterPincode'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  filterMembers();
}

function renderMembersTable() {
  const tbody = document.getElementById('membersTableBody');
  const countEl = document.getElementById('memberCount');
  if (!tbody) return;

  const total = membersData.length;
  const activeCount = membersData.filter(m => (m.status || '').toLowerCase() !== 'deactivated').length;
  // Badge must match the rows actually listed (which include deactivated), not just the active subset.
  if (countEl) countEl.textContent = total === activeCount
    ? `${total} members`
    : `${total} members (${activeCount} active)`;

  const start = (membersPage - 1) * MEMBERS_PER_PAGE;
  const slice = membersData.slice(start, start + MEMBERS_PER_PAGE);

  tbody.innerHTML = slice.length
    ? slice.map(m => memberRow(m)).join('')
    : `<tr><td colspan="100" style="padding:32px; text-align:center; color:var(--txt-muted);">No members found matching your filters.</td></tr>`;

  renderMembersPagination(total);
}

function yesNo(v) {
  if (v === 'Y' || v === 'y') return '<span class="badge badge-success" style="font-size:0.7rem;padding:2px 6px">Y</span>';
  if (v === 'N' || v === 'n' || !v) return '';
  return v;
}

function memberRow(m) {
  const isExpired = m.status && m.status.toLowerCase() === 'deactivated';
  const rowStyle  = isExpired ? ' style="opacity:0.5;filter:grayscale(0.6);"' : '';
  const statusBadge = m.status === 'Activated'
    ? '<span class="badge badge-success">Activated</span>'
    : m.status === 'Deactivated'
      ? `<span class="badge badge-gray" title="${esc(m.deactivationRemark || '')}">Deactivated</span>`
      : m.status
        ? `<span class="badge badge-gray">${m.status}</span>`
        : '';
  const deactivateItem = isExpired
    ? `<button class="act-item act-warn" onclick="toggleMemberActive('${m.uid}');closeActMenus()">\u2191 Reactivate</button>`
    : `<button class="act-item act-delete" onclick="toggleMemberActive('${m.uid}');closeActMenus()">\u2298 Deactivate</button>`;
  const v = (val) => val || '';

  const d = (val) => `<td style="font-size:0.82rem;white-space:nowrap">${formatDate(val)}</td>`;
  const yc = (val) => `<td style="text-align:center">${yesNo(val)}</td>`;

  return `
    <tr${rowStyle}>
      <td style="position:sticky;left:0;z-index:1;background:var(--bg-card);white-space:nowrap">
        <div class="act-menu" onclick="event.stopPropagation()">
          <button class="act-trigger" onclick="toggleActMenu(this)" title="Actions">⋮</button>
          <div class="act-dropdown">
            <button class="act-item act-view" onclick="viewMember('${m.uid}');closeActMenus()">\ud83d\udc41 View</button>
            ${canWrite() ? `<button class="act-item act-edit" onclick="editMember('${m.uid}');closeActMenus()">Edit</button>` : ''}
            ${canWrite() ? deactivateItem : ''}
          </div>
        </div>
      </td>
      <td>${v(m.sl)}</td>
<td><code style="font-size:0.78rem;color:var(--clr-navy-mid)" ${m.uid?.startsWith('PENDING-') ? 'data-pending title="UID not yet assigned"' : ''}>${v(m.uid)}</code></td>
      <td>${v(m.bslno)}</td>
      <td><strong>${v(m.name)}</strong></td>
      ${d(m.dateOfBirth)}
      ${d(m.dateOfRegistration)}
      ${d(m.dateOfFirstInitiation)}
      ${d(m.dateOfSecondInitiation)}
      <td>${v(m.snExt)}</td>
      <td>${v(m.ashram)}</td>
      <td style="font-size:0.78rem">${v(m.branchIdCard)}</td>
      <td>${v(m.city)}</td>
      <td>${v(m.state)}</td>
      <td>${v(m.pincode)}</td>
      <td>${v(m.country)}</td>
      <td>${v(m.mobile)}</td>
      <td>${v(m.mobile2)}</td>
      <td>${v(m.landline)}</td>
      <td>${v(m.officePhone)}</td>
      <td style="font-size:0.82rem">${v(m.email)}</td>
      <td style="font-size:0.82rem">${v(m.email2)}</td>
      <td>${v(m.bloodGroup)}</td>
      <td>${v(m.caste)}</td>
      <td>${v(m.nationality)}</td>
      <td>${v(m.qualification)}</td>
      <td>${v(m.occupation)}</td>
      <td>${v(m.designation)}</td>
      <td>${v(m.organization)}</td>
      <td>${v(m.profession)}</td>
      <td style="font-size:0.78rem">${v(m.professionCode)}</td>
      <td style="font-size:0.78rem">${v(m.commGridCode)}</td>
      <td style="font-size:0.78rem">${v(m.addressLine1)}</td>
      <td style="font-size:0.78rem">${v(m.addressLine2)}</td>
      <td style="font-size:0.78rem">${v(m.addressLine3)}</td>
      ${yc(m.mahila)}
      ${yc(m.youth)}
      ${yc(m.assocYouth)}
      ${yc(m.jrPreInit)}
      ${yc(m.srPreInit)}
      ${yc(m.crc)}
      ${yc(m.cca)}
      ${yc(m.santSu)}
      <td>${v(m.neeFirst)}</td>
      <td>${v(m.neeMiddle)}</td>
      <td>${v(m.neeLast)}</td>
      <td>${v(m.fatherTitle)}</td>
      <td>${v(m.fatherFirstName)}</td>
      <td>${v(m.fatherMiddleName)}</td>
      <td>${v(m.fatherLastName)}</td>
      <td style="font-size:0.82rem">${v(m.fatherBranch)}</td>
      <td>${v(m.fatherBslno)}</td>
      <td><code style="font-size:0.78rem">${v(m.fatherUid)}</code></td>
      ${d(m.fatherDoi)}
      <td>${v(m.fatherPhone)}</td>
      <td>${v(m.fatherCity)}</td>
      <td>${v(m.fatherState)}</td>
      <td>${v(m.motherTitle)}</td>
      <td>${v(m.motherFirstName)}</td>
      <td>${v(m.motherMiddleName)}</td>
      <td>${v(m.motherLastName)}</td>
      <td style="font-size:0.82rem">${v(m.motherBranch)}</td>
      <td>${v(m.motherBslno)}</td>
      <td><code style="font-size:0.78rem">${v(m.motherUid)}</code></td>
      ${d(m.motherDoi)}
      <td>${v(m.motherPhone)}</td>
      <td>${v(m.motherCity)}</td>
      <td>${v(m.motherState)}</td>
      <td>${v(m.spouseTitle)}</td>
      <td>${v(m.spouseFirstName)}</td>
      <td>${v(m.spouseMiddleName)}</td>
      <td>${v(m.spouseLastName)}</td>
      <td style="font-size:0.82rem">${v(m.spouseBranch)}</td>
      <td>${v(m.spouseBslno)}</td>
      <td><code style="font-size:0.78rem">${v(m.spouseUid)}</code></td>
      ${d(m.spouseDoi)}
      <td>${v(m.spousePhone)}</td>
      <td>${v(m.spouseCity)}</td>
      <td>${v(m.spouseState)}</td>
      <td style="font-size:0.82rem">${v(m.ref1Name)}</td>
      <td style="font-size:0.78rem">${v(m.ref1Address)}</td>
      <td style="font-size:0.82rem">${v(m.ref1Email)}</td>
      <td>${v(m.ref1Phone)}</td>
      <td style="font-size:0.82rem">${v(m.ref1Branch)}</td>
      <td>${v(m.ref1Relation)}</td>
      <td style="font-size:0.82rem">${v(m.ref2Name)}</td>
      <td style="font-size:0.78rem">${v(m.ref2Address)}</td>
      <td style="font-size:0.82rem">${v(m.ref2Email)}</td>
      <td>${v(m.ref2Phone)}</td>
      <td style="font-size:0.82rem">${v(m.ref2Branch)}</td>
      <td>${v(m.ref2Relation)}</td>
      ${d(m.dorYouth)}
      ${d(m.dateOfInitiationNew)}
      ${d(m.dateTransferIn)}
      <td style="font-size:0.82rem">${v(m.transferFromBranch)}</td>
      ${d(m.dateTransferOut)}
      <td style="font-size:0.82rem">${v(m.transferToBranch)}</td>
      ${d(m.dateOfExpire)}
      <td>${statusBadge}</td>
      <td style="font-size:0.82rem">${isExpired ? esc(m.deactivationRemark || '') : ''}</td>
    </tr>
  `;
}

function renderMembersPagination(total) {
  const el = document.getElementById('membersPagination');
  if (!el) return;
  const pages = Math.ceil(total / MEMBERS_PER_PAGE);
  if (pages <= 1) { el.innerHTML = ''; return; }

  const p = membersPage;
  const btn = (i, label, cls='') =>
    `<button class="page-btn ${cls}" onclick="gotoMembersPage(${i})">${label}</button>`;
  const disabled = (label, cls='') =>
    `<button class="page-btn ${cls}" disabled>${label}</button>`;

  let html = '';
  html += p === 1 ? disabled('‹ Prev') : btn(p - 1, '‹ Prev');

  const WINDOW = 2; // pages either side of current
  const showFirst = p > WINDOW + 2;
  const showLast  = p < pages - WINDOW - 1;

  if (showFirst) {
    html += btn(1, '1');
    html += disabled('…');
  }

  const lo = Math.max(1, p - WINDOW);
  const hi = Math.min(pages, p + WINDOW);
  for (let i = lo; i <= hi; i++) {
    html += btn(i, i, i === p ? 'active' : '');
  }

  if (showLast) {
    html += disabled('…');
    html += btn(pages, pages);
  }

  html += p === pages ? disabled('Next ›') : btn(p + 1, 'Next ›');
  html += `<span style="margin-left:12px;font-size:0.8rem;color:var(--txt-muted);align-self:center">Page ${p} of ${pages} &nbsp;|&nbsp; ${total} members</span>`;

  el.innerHTML = html;
}

function gotoMembersPage(page) {
  const pages = Math.ceil(membersData.length / MEMBERS_PER_PAGE);
  if (page < 1 || page > pages) return;
  membersPage = page;
  renderMembersTable();
}

// ── CRUD Modals ────────────────────────────
// ── Inline self-profile (card page, no modal) ────────────────
function renderSelfProfileInline(m) {
  const container = document.getElementById('membersContent');
  container.innerHTML = buildSelfProfileHTML(m);
}

function buildSelfProfileHTML(m) {
  const pf = (label, val) => val
    ? `<div>
        <div style="font-size:0.75rem;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--txt-muted);margin-bottom:3px">${label}</div>
        <div style="font-size:0.88rem;color:var(--txt-primary)">${val}</div>
       </div>`
    : '';
  const sec = title =>
    `<div style="grid-column:1/-1;font-weight:700;font-size:0.78rem;text-transform:uppercase;
       letter-spacing:.06em;color:var(--clr-saffron,#e07b29);margin-top:18px;padding-top:12px;
       border-top:1px solid var(--border);">${title}</div>`;
  const grid = (...fields) =>
    `<div class="profile-grid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px 20px;margin-top:8px;">
       ${fields.join('')}
     </div>`;
  const badge = label =>
    `<span style="display:inline-block;background:var(--clr-saffron,#e07b29);color:#fff;
       padding:3px 10px;border-radius:12px;font-size:0.75rem;margin:3px 4px 3px 0;">${label}</span>`;

  const flags = [
    m.mahila    === 'Y' && badge('Mahila Association'),
    m.youth     === 'Y' && badge('Youth Member'),
    m.assocYouth=== 'Y' && badge('Associate Youth'),
    m.jrPreInit === 'Y' && badge('Jr. Pre-Initiate'),
    m.srPreInit === 'Y' && badge('Sr. Pre-Initiate'),
    m.crc       === 'Y' && badge('CRC'),
    m.cca       === 'Y' && badge('CCA'),
    m.santSu    === 'Y' && badge('Sant-Su'),
  ].filter(Boolean).join('') || '<span style="color:var(--txt-muted);font-size:0.85rem;">—</span>';

  return `
    <div class="card self-profile" style="padding:var(--sp-lg);max-width:900px;margin:0 auto;">

      <!-- Header row -->
        <div class="profile-header-row" style="display:flex;align-items:center;gap:16px;margin-bottom:20px;flex-wrap:wrap;">
        <div style="width:60px;height:60px;border-radius:50%;background:var(--clr-saffron,#e07b29);
          color:#fff;display:flex;align-items:center;justify-content:center;
          font-size:1.6rem;font-weight:700;flex-shrink:0;">
          ${(m.name||'?').charAt(0).toUpperCase()}
        </div>
        <div style="flex:1;min-width:0;">
          <div style="font-size:1.15rem;font-weight:700;color:var(--txt-primary);">${m.name}</div>
          <div style="font-size:0.82rem;color:var(--txt-muted);margin-top:2px;">
            UID: <code style="font-size:0.8rem;">${m.uid||'—'}</code>
            ${[m.category, m.gender, m.status].filter(Boolean).map(v=>`&nbsp;·&nbsp; ${v}`).join('')}
          </div>
        </div>
        <button class="btn btn-saffron" onclick="editSelfProfileInline('${m.uid}')">Edit Profile</button>
      </div>

      <!-- Identity -->
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);">Identity</div>
      ${grid(
        pf('UID', m.uid), pf('BSL No.', m.bslno),
        pf('Category', m.category), pf('Gender', m.gender), pf('Marital Status', m.maritalStatus),
        pf('Previous Branch', m.previousBranch), pf('SN/EXT', m.snExt), pf('Ashram', m.ashram),
        pf('Branch I.D. Card', m.branchIdCard), pf('Record Status', m.status)
      )}

      <!-- Initiation Dates -->
      ${sec('Initiation Dates')}
      ${grid(
        pf('Date of Birth', formatDate(m.dateOfBirth)),
        pf('Reg. Date (Jigyasu)', formatDate(m.dateOfRegistration)),
        pf('1st Initiation', formatDate(m.dateOfFirstInitiation)),
        pf('2nd Initiation', formatDate(m.dateOfSecondInitiation)),
        pf('DOR (Youth)', formatDate(m.dorYouth)),
        pf('DOI (New Initiate)', formatDate(m.dateOfInitiationNew))
      )}

      <!-- Personal -->
      ${sec('Personal')}
      ${grid(
        pf('Blood Group', m.bloodGroup), pf('Caste', m.caste), pf('Nationality', m.nationality),
        pf('Nee First Name', m.neeFirst), pf('Nee Middle Name', m.neeMiddle), pf('Nee Last Name', m.neeLast)
      )}

      <!-- Contact -->
      ${sec('Contact')}
      ${grid(
        pf('Mobile 1', m.mobile), pf('Mobile 2', m.mobile2), pf('Landline', m.landline),
        pf('Office Phone', m.officePhone), pf('Email 1', m.email), pf('Email 2', m.email2)
      )}

      <!-- Address -->
      ${sec('Address')}
      ${grid(
        pf('Line 1', m.addressLine1), pf('Line 2', m.addressLine2), pf('Line 3', m.addressLine3),
        pf('City', m.city), pf('Pincode', m.pincode), pf('State', m.state), pf('Country', m.country)
      )}

      <!-- Professional -->
      ${sec('Professional')}
      ${grid(
        pf('Qualification', m.qualification), pf('Occupation', m.occupation), pf('Designation', m.designation),
        pf('Organization', m.organization), pf('Profession', m.profession),
        pf('Profession Code', m.professionCode), pf('Comm. Grid Code', m.commGridCode)
      )}

      <!-- Membership Flags -->
      ${sec('Membership Flags')}
      <div style="margin-top:8px;">${flags}</div>

      <!-- Father -->
      ${sec('Father')}
      ${grid(
        pf('Name', m.fatherName), pf('UID', m.fatherUid), pf('BSL No.', m.fatherBslno),
        pf('Branch', m.fatherBranch), pf('DOI', formatDate(m.fatherDoi)), pf('Phone', m.fatherPhone),
        pf('City', m.fatherCity), pf('State', m.fatherState)
      )}

      <!-- Mother -->
      ${sec('Mother')}
      ${grid(
        pf('Name', m.motherName), pf('UID', m.motherUid), pf('BSL No.', m.motherBslno),
        pf('Branch', m.motherBranch), pf('DOI', formatDate(m.motherDoi)), pf('Phone', m.motherPhone),
        pf('City', m.motherCity), pf('State', m.motherState)
      )}

      <!-- Spouse -->
      ${sec('Spouse')}
      ${grid(
        pf('Name', m.spouseName), pf('UID', m.spouseUid), pf('BSL No.', m.spouseBslno),
        pf('Branch', m.spouseBranch), pf('DOI', formatDate(m.spouseDoi)), pf('Phone', m.spousePhone),
        pf('City', m.spouseCity), pf('State', m.spouseState)
      )}

      <!-- Transfer / History -->
      ${sec('Transfer / History')}
      ${grid(
        pf('Transfer In', formatDate(m.dateTransferIn)), pf('From Branch', m.transferFromBranch),
        pf('Transfer Out', formatDate(m.dateTransferOut)), pf('To Branch', m.transferToBranch),
        pf('Date of Expire', formatDate(m.dateOfExpire))
      )}

      <button class="btn btn-saffron profile-edit-fab" onclick="editSelfProfileInline('${m.uid}')">✎ Edit Profile</button>
    </div>`;
}

function editSelfProfileInline(uid) {
  // Open the full tabbed edit modal in self-edit mode
  editMember(uid, true);
}

function viewMember(uid) {
  const m = MEMBERS.find(x => x.uid === uid);
  if (!m) return;
  const mf = (label, val) => modalField(label, val);
  const yBadge = v => v === 'Y' ? '<span class="badge badge-success">Yes</span>' : '';
  openModal(`
    <div class="modal-header">
      <h3>Member Details — ${m.name}</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <div style="overflow-y:auto;max-height:70vh;">
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:12px 0 6px">Identity</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('UID', m.uid)} ${mf('BSL No.', m.bslno)}
        ${mf('Name', m.name)} ${mf('Category', m.category)} ${mf('Gender', m.gender)}
        ${mf('Marital Status', m.maritalStatus)} ${mf('Previous Branch', m.previousBranch)} ${mf('Record Status', m.status)}
        ${m.status === 'Deactivated' ? mf('Deactivation Remark', esc(m.deactivationRemark || '')) : ''}
        ${mf('SN/EXT', m.snExt)} ${mf('Ashram', m.ashram)} ${mf('Branch I.D. Card', m.branchIdCard)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Initiation Dates</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Date of Birth', formatDate(m.dateOfBirth))}
        ${mf('Date of Reg. (Jigyasu)', formatDate(m.dateOfRegistration))}
        ${mf('Date of 1st Initiation', formatDate(m.dateOfFirstInitiation))}
        ${mf('Date of 2nd Initiation', formatDate(m.dateOfSecondInitiation))}
        ${mf('DOR (Youth)', formatDate(m.dorYouth))}
        ${mf('DOI (New Initiate)', formatDate(m.dateOfInitiationNew))}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Personal</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Blood Group', m.bloodGroup)} ${mf('Caste', m.caste)} ${mf('Nationality', m.nationality)}
        ${mf('Nee First Name', m.neeFirst)} ${mf('Nee Middle Name', m.neeMiddle)} ${mf('Nee Last Name', m.neeLast)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Contact</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Mobile-1', m.mobile)} ${mf('Mobile-2', m.mobile2)} ${mf('Landline', m.landline)}
        ${mf('Office Phone', m.officePhone)} ${mf('Email-1', m.email)} ${mf('Email-2', m.email2)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Address</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Line 1', m.addressLine1)} ${mf('Line 2', m.addressLine2)} ${mf('Line 3', m.addressLine3)}
        ${mf('City', m.city)} ${mf('Pincode', m.pincode)} ${mf('State', m.state)}
        ${mf('Country', m.country)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Professional</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Qualification', m.qualification)} ${mf('Occupation', m.occupation)} ${mf('Designation', m.designation)}
        ${mf('Organization', m.organization)} ${mf('Profession', m.profession)} ${mf('Profession Code', m.professionCode)}
        ${mf('Comm. Grid Code', m.commGridCode)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Membership Flags</div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;padding:4px 0 8px">
        ${m.mahila === 'Y' ? '<span class="badge badge-info">Mahila Association</span>' : ''}
        ${m.youth === 'Y' ? '<span class="badge badge-info">Youth Member</span>' : ''}
        ${m.assocYouth === 'Y' ? '<span class="badge badge-info">Associate Youth</span>' : ''}
        ${m.jrPreInit === 'Y' ? '<span class="badge badge-info">Jr. Pre-Initiate</span>' : ''}
        ${m.srPreInit === 'Y' ? '<span class="badge badge-info">Sr. Pre-Initiate</span>' : ''}
        ${m.crc === 'Y' ? '<span class="badge badge-info">CRC</span>' : ''}
        ${m.cca === 'Y' ? '<span class="badge badge-info">CCA</span>' : ''}
        ${m.santSu === 'Y' ? '<span class="badge badge-info">Sant-Su</span>' : ''}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Father</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Name', m.fatherName)} ${mf('UID', m.fatherUid)} ${mf('BSL No.', m.fatherBslno)}
        ${mf('Branch', m.fatherBranch)} ${mf('DOI', formatDate(m.fatherDoi))} ${mf('Phone', m.fatherPhone)}
        ${mf('City', m.fatherCity)} ${mf('State', m.fatherState)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Mother</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Name', m.motherName)} ${mf('UID', m.motherUid)} ${mf('BSL No.', m.motherBslno)}
        ${mf('Branch', m.motherBranch)} ${mf('DOI', formatDate(m.motherDoi))} ${mf('Phone', m.motherPhone)}
        ${mf('City', m.motherCity)} ${mf('State', m.motherState)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Spouse</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${mf('Name', m.spouseName)} ${mf('UID', m.spouseUid)} ${mf('BSL No.', m.spouseBslno)}
        ${mf('Branch', m.spouseBranch)} ${mf('DOI', formatDate(m.spouseDoi))} ${mf('Phone', m.spousePhone)}
        ${mf('City', m.spouseCity)} ${mf('State', m.spouseState)}
      </div>
      <div style="font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:14px 0 6px">Transfer / History</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-sm);">
        ${mf('Transfer In', formatDate(m.dateTransferIn))} ${mf('From Branch', m.transferFromBranch)}
        ${mf('Transfer Out', formatDate(m.dateTransferOut))} ${mf('To Branch', m.transferToBranch)}
        ${mf('Date of Expire', formatDate(m.dateOfExpire))}
      </div>
    </div>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end">
      <button class="btn btn-primary" onclick="closeForcedModal()">Close</button>
    </div>
  `);
}

function switchEditTab(name, btn) {
  document.querySelectorAll('.etab-pane').forEach(p => { p.style.display = 'none'; });
  document.querySelectorAll('.edit-tab').forEach(b => b.classList.remove('active'));
  const pane = document.getElementById('etab-' + name);
  if (pane) pane.style.display = pane.dataset.display || 'grid';
  if (btn) {
    btn.classList.add('active');
    btn.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
  }
  const scroller = document.querySelector('.edit-scroll');
  if (scroller) scroller.scrollTop = 0;
  _updateEditNextBtn();
}

function editMember(uid, isSelfEdit = false) {
  const m = MEMBERS.find(x => x.uid === uid);
  if (!m) return;

  // Escape for HTML attribute values
  const ea = v => String(v ?? '').replace(/&/g,'&amp;').replace(/"/g,'&quot;');
  // Date fields → yyyy-MM-dd for <input type="date">. Handles ISO and RFC/GMT (e.g. "Sat, 23 Dec 1995 00:00:00 GMT").
  const dt = v => {
    if (!v) return '';
    const s = String(v);
    const iso = s.match(/^\d{4}-\d{2}-\d{2}/);
    if (iso) return iso[0];
    const d = new Date(s);
    if (isNaN(d.getTime())) return '';
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth()+1).padStart(2,'0')}-${String(d.getUTCDate()).padStart(2,'0')}`;
  };

  const fld = (id, label, val, type='text', readonly=false) =>
    `<div class="form-field"><label>${label}</label><input id="${id}" type="${type}" value="${ea(type==='date' ? dt(val) : val)}" ${readonly ? 'readonly style="opacity:0.5;cursor:not-allowed"' : ''}/></div>`;

  // Stored as Y/N, shown as Yes/No.
  const ynSel = (id, label, val) => {
    const v = String(val ?? '').trim().toUpperCase();
    const opts = [['', '—'], ['Y', 'Yes'], ['N', 'No']];
    return `<div class="form-field"><label>${label}</label><select id="${id}">${
      opts.map(([o, t]) => `<option value="${o}" ${v === o ? 'selected' : ''}>${t}</option>`).join('')
    }</select></div>`;
  };

  const sel = (id, label, val, opts) =>
    `<div class="form-field"><label>${label}</label><select id="${id}">${opts.map(o=>`<option value="${ea(o)}" ${String(val)===String(o)?'selected':''}>${o||'—'}</option>`).join('')}</select></div>`;

  const ynsEl = (id, label, val) => sel(id, label, val, ['','Y','N']);

  // Mandatory field with an N/A checkbox (text/date). Ticking N/A fills "N/A" (or clears a date) and disables.
  const fldNA = (id, label, val, type='text') => {
    const isNA = String(val ?? '').trim() === 'N/A';
    return `<div class="form-field">
      <label>${label} <span style="color:var(--clr-red)">*</span></label>
      <input id="${id}" type="${type}" value="${ea(type==='date' ? dt(val) : val)}" ${isNA ? 'disabled' : ''}/>
      <label class="na-chk"><input type="checkbox" data-na="${id}" onchange="toggleNAField(this)" ${isNA ? 'checked' : ''}/> N/A</label>
    </div>`;
  };
  // Mandatory dropdown with an N/A checkbox.
  const selNA = (id, label, val, opts) => {
    const isNA = String(val ?? '').trim() === 'N/A';
    const allOpts = [...opts];
    if (val && !allOpts.map(String).includes(String(val))) allOpts.push(val);
    if (isNA && !allOpts.includes('N/A')) allOpts.push('N/A');
    return `<div class="form-field">
      <label>${label} <span style="color:var(--clr-red)">*</span></label>
      <select id="${id}" ${isNA ? 'disabled' : ''}>${allOpts.map(o=>`<option value="${ea(o)}" ${String(val)===String(o)?'selected':''}>${o||'—'}</option>`).join('')}</select>
      <label class="na-chk"><input type="checkbox" data-na="${id}" onchange="toggleNAField(this)" ${isNA ? 'checked' : ''}/> N/A</label>
    </div>`;
  };

  const secHdr = txt => `<div style="grid-column:1/-1;font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:8px 0 2px">${txt}</div>`;

  // Read-only display the user cannot change; NOT submitted (so the DB value is preserved).
  const frozen = (label, val, note='', type='text') =>
    `<div class="form-field"><label>${label}</label>
      <input class="frozen-input" type="${type}" value="${ea(val)}" readonly/>
      ${note ? `<div style="font-size:0.68rem;color:var(--txt-muted);margin-top:3px">${note}</div>` : ''}</div>`;

  // Dropdown that preserves an existing value even if it isn't one of the options.
  const selP = (id, label, val, opts, mandatory = false) => {
    const cur = val == null ? '' : String(val);
    const all = opts.map(o => (typeof o === 'object' ? o : { value: o, label: o }));
    if (cur && !all.some(o => String(o.value) === cur)) all.push({ value: cur, label: cur + ' (current)' });
    return `<div class="form-field"><label>${label}${mandatory ? ' <span style="color:var(--clr-red)">*</span>' : ''}</label>
      <select id="${id}">${all.map(o => `<option value="${ea(o.value)}" ${cur === String(o.value) ? 'selected' : ''}>${o.label || '—'}</option>`).join('')}</select></div>`;
  };

  // Yes/No stored as Y/N; blank defaults to "N".
  const ynN = (id, label, val) => {
    const v = (String(val ?? '').trim().toUpperCase()) || 'N';
    return `<div class="form-field"><label>${label}</label><select id="${id}">
      <option value="Y" ${v === 'Y' ? 'selected' : ''}>Yes</option>
      <option value="N" ${v === 'N' ? 'selected' : ''}>No</option></select></div>`;
  };

  // Mandatory field with no N/A option (plain, but still marked required).
  const fldReq = (id, label, val, type='text') =>
    `<div class="form-field"><label>${label} <span style="color:var(--clr-red)">*</span></label>
      <input id="${id}" type="${type}" value="${ea(type==='date' ? dt(val) : val)}"/></div>`;

  // Mandatory dropdown restricted to the standard list only (no free-text/appended values).
  const selStd = (id, label, val, opts) =>
    `<div class="form-field"><label>${label} <span style="color:var(--clr-red)">*</span></label>
      <select id="${id}">${opts.map(o=>`<option value="${ea(o)}" ${String(val)===String(o)?'selected':''}>${o||'—'}</option>`).join('')}</select></div>`;

  // Whether living in Soami Nagar — exactly 2 choices (Yes/No), defaults to No.
  const snYN = (id, label, val) => {
    const isWithin = String(val ?? '').trim() === 'Within SN';
    return `<div class="form-field"><label>${label}</label><select id="${id}">
      <option value="Within SN" ${isWithin ? 'selected' : ''}>Yes</option>
      <option value="Outside SN" ${!isWithin ? 'selected' : ''}>No</option></select></div>`;
  };

  // Strip an honorific prefix (PB / PBN) for display only.
  const STATE_OPTS = ['', 'Andhra Pradesh','Arunachal Pradesh','Assam','Bihar','Chhattisgarh','Goa','Gujarat','Haryana','Himachal Pradesh','Jharkhand','Karnataka','Kerala','Madhya Pradesh','Maharashtra','Manipur','Meghalaya','Mizoram','Nagaland','Odisha','Punjab','Rajasthan','Sikkim','Tamil Nadu','Telangana','Tripura','Uttar Pradesh','Uttarakhand','West Bengal','Andaman and Nicobar Islands','Chandigarh','Dadra and Nagar Haveli and Daman and Diu','Delhi','Jammu and Kashmir','Ladakh','Lakshadweep','Puducherry'];
  const QUAL_OPTS  = ['', 'Below High School','Secondary School','Diploma','Graduate','Post Graduate','Doctorate'];
  const OCC_OPTS   = ['', 'Employed - Private','Employed - Govt','Self Employed','Student','Retired','Homemaker','Unemployed','Unable to Work'];
  const BLOOD_OPTS = ['', 'A+','A-','B+','B-','O+','O-','AB+','AB-'];
  // Seva interest options — kept in sync with the registration form's SEVA_OPTIONS list.
  const SEVA_OPTIONS = [
    'Dayalbagh Field Security: 1 Week Seva Duty in Dayalbagh Fields',
    'Horticulture: Seva in Satsang Hall Grounds',
    'Night Pehna: Patrolling of Satsang Institutions',
    'Medical Assistance: Blood Donation',
    'Medical Assistance: Duties at Hospitals',
    'Medical Assistance: Pick & Drop',
    'Medical Assistance: Other (As Required)',
    'Communication Grid: Pick & Drop',
    'Communication Grid: Assistance to Senior Satsangis',
    'Communication Grid: Other (As Required)',
    'Youth Association: As per Defined Guidelines',
    'Youth Association: As Advised by BS',
    'Mahila Association: As per Requirement',
    'Mahila Association: As per Requirement (Secretary role)',
    'Data Management: Data Entry in System',
    'MCREIC: Course Facilitator',
    'MCREIC: Attendance Management',
    'DEI Distance Education: Teaching & Coordinating',
    'CRC: As per Defined Guidelines',
  ];
  const sevaSelected = String(m.sevaInterests || '').split(',').map(s => s.trim()).filter(Boolean);
  const isSA = (typeof isSuperAdmin === 'function') && isSuperAdmin();
  // Admin/superadmin may edit frozen fields (incl. UID, BSL, dates) when managing another member;
  // when editing their own profile (isSelfEdit) those fields stay frozen like any other member.
  const canUnlock = (typeof isAdmin === 'function') && isAdmin() && !isSelfEdit;

  openModal(`
    <div class="modal-header">
      <h3>Edit Member — ${ea(m.name)}</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>

    <div class="edit-tabs">
      <button class="edit-tab active"        onclick="switchEditTab('mandatory',this)">Mandatory (Form A)</button>
      <button class="edit-tab"               onclick="switchEditTab('personal',this)">Personal</button>
      <button class="edit-tab"               onclick="switchEditTab('professional',this)">Professional</button>
      <button class="edit-tab"               onclick="switchEditTab('seva',this)">Seva</button>
      <button class="edit-tab"               onclick="switchEditTab('flags',this)">Flags</button>
      <button class="edit-tab"               onclick="switchEditTab('family',this)">Family</button>
      ${canUnlock ? `<button class="edit-tab"     onclick="switchEditTab('admin',this)">Admin / Transfer</button>` : ''}
    </div>

    <style>
      .na-chk{display:inline-flex;align-items:center;gap:4px;font-size:0.68rem;color:var(--txt-muted);margin-top:3px;cursor:pointer;font-weight:400;text-transform:none;letter-spacing:0}
      .na-chk input{width:13px;height:13px;accent-color:var(--clr-saffron);margin:0}
      .etab-pane input:disabled,.etab-pane select:disabled{background:#f1f5f9;color:#94a3b8;cursor:not-allowed}
      [data-theme="dark"] .etab-pane input:disabled,[data-theme="dark"] .etab-pane select:disabled{background:rgba(255,255,255,0.05);color:var(--txt-muted)}
      .etab-pane input[type="text"]{text-transform:uppercase}
    </style>

    <div class="edit-scroll" style="overflow-y:auto;max-height:58vh;padding-right:4px;">

      <!-- ── MANDATORY (FORM A) ──────────────── -->
      <div id="etab-mandatory" class="etab-pane" data-display="grid"
           style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${canUnlock ? fld('em_uid', 'UID', m.uid) : frozen('UID', m.uid)}
        ${frozen('Full Name', m.name)}
        ${canUnlock ? selP('em_category', 'Category', m.category, [
          '', 'Initiated', 'Jigyasu',
          { value: 'Superhumane', label: 'Superhumane (Children)' },
          'Others', 'Other Branch'
        ], true) : frozen('Category', m.category)}
        ${canUnlock ? selP('em_gender', 'Gender', m.gender, ['','Male','Female','Other'], true) : frozen('Gender', m.gender)}
        <input id="em_doi" type="hidden" value="${m.dateOfInitiation || ''}" />
        ${canUnlock ? fld('em_dob', 'Date of Birth', m.dateOfBirth, 'date') : frozen('Date of Birth', dt(m.dateOfBirth), '', 'date')}
        ${canUnlock ? fld('em_doi1', 'Date of First Initiation', m.dateOfFirstInitiation, 'date') : frozen('Date of First Initiation', dt(m.dateOfFirstInitiation), '', 'date')}
        ${canUnlock ? fldNA('em_doi2', 'Date of Second Initiation', m.dateOfSecondInitiation, 'date') : frozen('Date of Second Initiation', dt(m.dateOfSecondInitiation), '', 'date')}
        ${fldNA('em_email', 'Email', m.email, 'email')}
        ${fldReq('em_caste',     'Caste',                     m.caste)}
        ${fldReq('em_nationality','Nationality',              m.nationality)}
        ${selStd('em_qual',     'Qualification',             m.qualification, QUAL_OPTS)}
        ${selStd('em_occ',      'Occupation',                m.occupation, OCC_OPTS)}
        ${fldReq('em_addr1',     'Address',                   m.addressLine1)}
        ${fldReq('em_city',      'City',                      m.city)}
        ${fldReq('em_pincode',   'Pincode',                   m.pincode)}
        ${selNA('em_state',     'State',                     m.state, STATE_OPTS)}
        ${fldReq('em_country',   'Country',                   m.country)}
        ${fld('em_mobile', 'Mobile (10 digits)', m.mobile)}
        ${selP('em_fTitle',     'Father Title',              m.fatherTitle, ['','Mr.','Pb.'], true)}
        ${fldReq('em_fFirst',    'Father Full Name',          m.fatherFirstName)}
        ${selP('em_sTitle',     'Spouse Title',              m.spouseTitle, ['','Pb.','Pbn.','Mr.','Ms.'])}
        ${fld('em_sFirst',      'Spouse Full Name',          m.spouseFirstName)}
        ${fldReq('em_neeFirst',  'Nee (Name)',                m.neeFirst)}
        ${frozen('Record Status', m.status)}
        <div style="grid-column:1/-1;font-size:0.72rem;color:var(--txt-muted);margin-top:4px;padding-top:8px;border-top:1px solid var(--border)">
          To change any of the frozen fields above, please contact the help desk.
        </div>
      </div>

      <!-- ── PERSONAL ────────────────────────── -->
      <div id="etab-personal" class="etab-pane" data-display="grid"
           style="display:none;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${canUnlock ? fld('em_bslno', 'BSL No.', m.bslno) : frozen('BSL No.', m.bslno, 'Frozen — contact the help desk')}
        ${selP('em_blood',      'Blood Group',            m.bloodGroup, BLOOD_OPTS)}
        ${fld('em_dor',         'Date of Reg. (Jigyasu)', m.dateOfRegistration,      'date')}
        ${sel('em_marital',     'Marital Status',         m.maritalStatus, ['','Single','Married','Widowed','Divorced'])}
        ${fld('em_prevBranch',  'Previous Branch',        m.previousBranch)}
        ${ynN('em_ashram',      'Whether living in Satsang Ashram House',              m.ashram)}
        ${snYN('em_snext',      'Whether living in Soami Nagar',                      m.snExt)}
      </div>

      <!-- ── PROFESSIONAL ──────────────────── -->
      <div id="etab-professional" class="etab-pane" data-display="grid"
           style="display:none;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${fld('em_desig',     'Designation',      m.designation)}
        ${fld('em_org',       'Organization',     m.organization)}
        ${fld('em_prof',      'Profession',       m.profession)}
        ${fld('em_profCode',  'Profession Code',  m.professionCode)}
        ${canUnlock ? fld('em_commGrid', 'Comm. Grid Code', m.commGridCode) : frozen('Comm. Grid Code', m.commGridCode)}
      </div>

      <!-- ── SEVA ───────────────────────────── -->
      <div id="etab-seva" class="etab-pane" data-display="grid"
           style="display:none;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        <div style="grid-column:1/-1;font-weight:700;font-size:0.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--txt-muted);margin:8px 0 2px">Seva Interests</div>
        <div class="seva-opts" style="grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px">
          ${SEVA_OPTIONS.map(val => `<label class="seva-opt" style="display:flex;align-items:center;gap:6px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:0.78rem;cursor:pointer">
            <input type="checkbox" class="em-seva-chk" value="${ea(val)}" ${sevaSelected.includes(val) ? 'checked' : ''}/> ${ea(val)}
          </label>`).join('')}
        </div>
      </div>

      <!-- ── FLAGS ─────────────────────────── -->
      <div id="etab-flags" class="etab-pane" data-display="block" style="display:none;">
        <div class="edit-grid-flags" style="display:grid;grid-template-columns:repeat(4,1fr);gap:var(--sp-sm);">
          ${ynN('em_mahila',    'Mahila Association', m.mahila)}
          ${ynN('em_youth',     'Youth',           m.youth)}
          ${ynN('em_assocYouth','Associate Youth',  m.assocYouth)}
          ${ynN('em_jrPreInit', 'Jr. Pre-Initiate', m.jrPreInit)}
          ${ynN('em_srPreInit', 'Sr. Pre-Initiate', m.srPreInit)}
          ${ynN('em_crc',       'CRC',             m.crc)}
          ${ynN('em_cca',       'CCA',             m.cca)}
          ${ynN('em_santSu',    'Sant-Su',         m.santSu)}
        </div>
      </div>

      <!-- ── FAMILY ────────────────────────── -->
      <div id="etab-family" class="etab-pane" data-display="block" style="display:none;">
        <div class="edit-grid-family" style="display:grid;grid-template-columns:repeat(4,1fr);gap:var(--sp-sm);">
          ${secHdr('Father')}
          ${frozen('Name', composeName(m.fatherTitle, m.fatherFirstName, m.fatherMiddleName, m.fatherLastName), 'From the Mandatory (Form A) tab')}
          ${fld('em_fBranch', 'Branch',      m.fatherBranch)}
          ${fld('em_fBsl',    'BSL',         m.fatherBslno)}
          ${fld('em_fUid',    'UID',         m.fatherUid)}
          ${fld('em_fDoi',    'Date of First Initiation', m.fatherDoi,  'date')}
          ${fld('em_fPhone',  'Mobile',      m.fatherPhone)}
          ${fld('em_fCity',   'City',        m.fatherCity)}
          ${selP('em_fState', 'State',       m.fatherState, STATE_OPTS)}
          ${fld('em_fCountry','Country',     m.fatherCountry)}

          ${secHdr('Mother')}
          ${selP('em_mTitle', 'Title',       m.motherTitle, ['','Pbn.','Ms.'])}
          ${fld('em_mFirst',  'Name',        m.motherFirstName)}
          ${fld('em_mBranch', 'Branch',      m.motherBranch)}
          ${fld('em_mBsl',    'BSL',         m.motherBslno)}
          ${fld('em_mUid',    'UID',         m.motherUid)}
          ${fld('em_mDoi',    'Date of First Initiation', m.motherDoi,  'date')}
          ${fld('em_mPhone',  'Mobile',      m.motherPhone)}
          ${fld('em_mCity',   'City',        m.motherCity)}
          ${selP('em_mState', 'State',       m.motherState, STATE_OPTS)}
          ${fld('em_mCountry','Country',     m.motherCountry)}

          ${secHdr('Spouse')}
          ${frozen('Name', composeName(m.spouseTitle, m.spouseFirstName, m.spouseMiddleName, m.spouseLastName), 'From the Mandatory (Form A) tab')}
          ${fld('em_sBranch', 'Branch',      m.spouseBranch)}
          ${fld('em_sBsl',    'BSL',         m.spouseBslno)}
          ${fld('em_sUid',    'UID',         m.spouseUid)}
          ${fld('em_sDoi',    'Date of First Initiation', m.spouseDoi,  'date')}
          ${fld('em_sPhone',  'Mobile',      m.spousePhone)}
          ${fld('em_sCity',   'City',        m.spouseCity)}
          ${selP('em_sState', 'State',       m.spouseState, STATE_OPTS)}
          ${fld('em_sCountry','Country',     m.spouseCountry)}
        </div>
      </div>

      ${canUnlock ? `
      <!-- ── ADMIN / TRANSFER (admins & superadmins) ─ -->
      <div id="etab-admin" class="etab-pane" data-display="grid"
           style="display:none;grid-template-columns:1fr 1fr 1fr;gap:var(--sp-sm);">
        ${fld('em_dorYouth',     'DOR Youth',              m.dorYouth,            'date')}
        ${fld('em_doiNew',       'DOI (New Initiate)',      m.dateOfInitiationNew, 'date')}
        ${fld('em_transferIn',   'Transfer In Date',        m.dateTransferIn,      'date')}
        ${fld('em_transferFrom', 'Transfer From Branch',    m.transferFromBranch)}
        ${fld('em_transferOut',  'Transfer Out Date',       m.dateTransferOut,     'date')}
        ${fld('em_transferTo',   'Transfer To Branch',      m.transferToBranch)}
        ${fld('em_dateExpire',   'Date of Expire',          m.dateOfExpire,        'date')}
      </div>` : ''}

    </div>

    <div class="edit-footer" style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button type="button" class="btn btn-outline edit-next-btn" onclick="nextEditTab()">Next ›</button>
      <button id="editMemberSaveBtn" class="btn btn-primary" onclick="saveMemberEdit('${ea(uid)}', ${isSelfEdit})">Save Changes</button>
    </div>
  `, true);

  document.getElementById('modalBox').classList.add('modal-member-edit');
  // Phone keypad / email keyboard on mobile; max lengths match the save-time validation.
  [['em_mobile', 'tel', 10], ['em_fPhone', 'tel', 10], ['em_mPhone', 'tel', 10], ['em_sPhone', 'tel', 10],
   ['em_pincode', 'numeric', 6], ['em_email', 'email', 0]].forEach(([id, mode, max]) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.setAttribute('inputmode', mode);
    if (max) el.setAttribute('maxlength', String(max));
  });
  _updateEditNextBtn();
}

function _updateEditNextBtn() {
  const tabs = [...document.querySelectorAll('.edit-tab')];
  const btn  = document.querySelector('.edit-next-btn');
  if (btn) btn.hidden = tabs.findIndex(t => t.classList.contains('active')) >= tabs.length - 1;
}

function nextEditTab() {
  const tabs = [...document.querySelectorAll('.edit-tab')];
  const next = tabs[tabs.findIndex(t => t.classList.contains('active')) + 1];
  if (next) next.click();
}

// Toggle an N/A checkbox for a mandatory edit field: fill "N/A" (or clear a date) and disable, or restore.
function toggleNAField(chk) {
  const el = document.getElementById(chk.dataset.na);
  if (!el) return;
  if (chk.checked) {
    el.dataset.prev = el.value;
    if (el.tagName === 'SELECT') {
      if (![...el.options].some(o => o.value === 'N/A')) el.add(new Option('N/A', 'N/A'));
      el.value = 'N/A';
    } else if (el.type === 'date') {
      el.value = '';
    } else {
      el.value = 'N/A';
    }
    el.disabled = true;
  } else {
    el.disabled = false;
    el.value = el.dataset.prev || '';
  }
}

async function saveMemberEdit(uid, isSelfEdit = false) {
  const gEl = id => document.getElementById(id);

  // A field is dirty only if the user changed it from what the form opened with. Untouched fields
  // are never sent, so form defaults (Y/N "No", uppercase, unknown dropdown values) can't overwrite data.
  const isDirty = el => {
    if (el.tagName === 'SELECT') {
      const def = [...el.options].find(o => o.defaultSelected) || el.options[0];
      return el.value !== (def ? def.value : '');
    }
    return el.value !== el.defaultValue;
  };
  const dirtyEl = id => { const el = gEl(id); return el && isDirty(el) ? el : null; };

  // Mobile (member's own) — required, 10 digits.
  const mob = dirtyEl('em_mobile');
  if (mob) {
    const v = (mob.value || '').trim();
    if (!v || v.toUpperCase() === 'N/A') { showToast('Mobile is required.', 'error'); mob.focus(); return; }
    if (!/^\d{10}$/.test(v)) { showToast('Mobile must be exactly 10 digits.', 'error'); mob.focus(); return; }
  }
  // Family mobiles — optional, but 10 digits if entered.
  for (const [id, who] of [['em_fPhone','Father'],['em_mPhone','Mother'],['em_sPhone','Spouse']]) {
    const el = dirtyEl(id);
    if (el) { const v = (el.value || '').trim(); if (v && !/^\d{10}$/.test(v)) { showToast(`${who} mobile must be 10 digits.`, 'error'); el.focus(); return; } }
  }

  const payload = {};
  const put     = (key, id) => { const el = dirtyEl(id); if (el) payload[key] = el.type === 'text' ? (el.value || '').toUpperCase() : el.value; };
  const putDate = (key, id) => { const el = dirtyEl(id); if (el) payload[key] = el.value || null; };

  put('category','em_category');            put('gender','em_gender');
  putDate('dateOfBirth','em_dob');          putDate('dateOfFirstInitiation','em_doi1');
  putDate('dateOfSecondInitiation','em_doi2');
  put('uid','em_uid');
  put('email','em_email');
  put('caste','em_caste');                  put('nationality','em_nationality');
  put('qualification','em_qual');           put('occupation','em_occ');
  put('addressLine1','em_addr1');           put('city','em_city');           put('pincode','em_pincode');
  put('state','em_state');                  put('country','em_country');     put('mobile','em_mobile');
  put('fatherTitle','em_fTitle');           put('fatherFirstName','em_fFirst'); put('neeFirst','em_neeFirst');
  // Full Name is a single field now — when it changes, clear the legacy split columns so old data can't re-append.
  if ('fatherFirstName' in payload) { payload.fatherMiddleName = ''; payload.fatherLastName = ''; }

  put('bslno','em_bslno');
  put('bloodGroup','em_blood');             putDate('dateOfRegistration','em_dor');
  put('maritalStatus','em_marital');        put('previousBranch','em_prevBranch');
  put('ashram','em_ashram');                put('snExt','em_snext');

  put('designation','em_desig');            put('organization','em_org');
  put('profession','em_prof');              put('professionCode','em_profCode');
  put('commGridCode','em_commGrid');
  const sevaChks = Array.from(document.querySelectorAll('.em-seva-chk'));
  if (sevaChks.some(c => c.checked !== c.defaultChecked)) {
    payload.sevaInterests = sevaChks.filter(c => c.checked).map(c => c.value).join(', ');
  }

  put('mahila','em_mahila');   put('youth','em_youth');   put('assocYouth','em_assocYouth');
  put('jrPreInit','em_jrPreInit'); put('srPreInit','em_srPreInit');
  put('crc','em_crc');         put('cca','em_cca');       put('santSu','em_santSu');

  put('fatherBranch','em_fBranch'); put('fatherBslno','em_fBsl'); put('fatherUid','em_fUid');
  putDate('fatherDoi','em_fDoi'); put('fatherPhone','em_fPhone'); put('fatherCity','em_fCity');
  put('fatherState','em_fState'); put('fatherCountry','em_fCountry');

  put('motherTitle','em_mTitle'); put('motherFirstName','em_mFirst'); put('motherBranch','em_mBranch');
  put('motherBslno','em_mBsl'); put('motherUid','em_mUid'); putDate('motherDoi','em_mDoi');
  put('motherPhone','em_mPhone'); put('motherCity','em_mCity'); put('motherState','em_mState'); put('motherCountry','em_mCountry');
  if ('motherFirstName' in payload) { payload.motherMiddleName = ''; payload.motherLastName = ''; }

  put('spouseTitle','em_sTitle'); put('spouseFirstName','em_sFirst'); put('spouseBranch','em_sBranch');
  put('spouseBslno','em_sBsl'); put('spouseUid','em_sUid'); putDate('spouseDoi','em_sDoi');
  put('spousePhone','em_sPhone'); put('spouseCity','em_sCity'); put('spouseState','em_sState'); put('spouseCountry','em_sCountry');
  if ('spouseFirstName' in payload) { payload.spouseMiddleName = ''; payload.spouseLastName = ''; }

  putDate('dorYouth','em_dorYouth'); putDate('dateOfInitiationNew','em_doiNew');
  putDate('dateTransferIn','em_transferIn'); put('transferFromBranch','em_transferFrom');
  putDate('dateTransferOut','em_transferOut'); put('transferToBranch','em_transferTo');
  putDate('dateOfExpire','em_dateExpire');

  // An empty admin payload would hit the status-only path on the server and reset the status.
  if (!Object.keys(payload).length) {
    closeForcedModal();
    showToast('No changes to save.');
    return;
  }

  const btn = document.getElementById('editMemberSaveBtn');
  setButtonLoading(btn, true, 'Saving…');
  try {
    await apiPut('/api/members/' + uid + (isSelfEdit ? '/self' : ''), payload);
    await reloadMembers();
    renderCache.delete('members');
    closeForcedModal();
    if (isSelfEdit || !isAdmin()) {
      renderMembers();
    } else {
      filterMembers();
    }
    showToast('Member updated successfully!', 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

async function toggleMemberActive(uid) {
  const m = MEMBERS.find(x => x.uid === uid);
  if (!m) return;
  const newStatus = m.status === 'Deactivated' ? 'Activated' : 'Deactivated';
  const action    = newStatus === 'Deactivated' ? 'Deactivate' : 'Reactivate';
  openModal(`
    <div class="modal-header">
      <h3>${action} Member</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <p>${action} <strong>${m.name}</strong> (${m.uid})?<br/>
    <span style="color:var(--txt-muted);font-size:0.85rem;">The record will be kept in the database — only marked ${newStatus.toLowerCase()}.</span></p>
    ${newStatus === 'Deactivated' ? `
    <div class="form-field" style="margin-top:var(--sp-md)">
      <label>Remark <span style="color:var(--clr-red)">*</span></label>
      <textarea id="deactRemark" rows="3" maxlength="500"></textarea>
    </div>` : ''}
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button id="confirmToggleBtn" class="btn ${newStatus === 'Deactivated' ? 'btn-danger' : 'btn-saffron'}" onclick="confirmToggleMember('${uid}', '${newStatus}')">${action}</button>
    </div>
  `);
}

async function confirmToggleMember(uid, newStatus) {
  const m = MEMBERS.find(x => x.uid === uid);
  if (!m) return;
  const remarkEl = document.getElementById('deactRemark');
  const remark   = (remarkEl?.value || '').trim();
  if (newStatus === 'Deactivated' && !remark) {
    showToast('Please enter a remark.', 'error');
    remarkEl?.focus();
    return;
  }
  const btn = document.getElementById('confirmToggleBtn');
  setButtonLoading(btn, true, newStatus === 'Deactivated' ? 'Deactivating…' : 'Reactivating…');
  try {
    await apiPut('/api/members/' + uid, newStatus === 'Deactivated' ? { status: newStatus, statusRemark: remark } : { status: newStatus });
    await reloadMembers();
    await reloadDashStats();
    renderCache.delete('dashboard');
    closeForcedModal();
    filterMembers();
    showToast(newStatus === 'Deactivated' ? 'Member deactivated.' : 'Member reactivated!', newStatus === 'Deactivated' ? '' : 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

function openAddMemberModal() {
  openModal(`
    <div class="modal-header">
      <h3>Add New Member</h3>
      <button class="modal-close" onclick="closeForcedModal()">✕</button>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-md);">
      <div class="form-field"><label>UID *</label><input id="am_uid" placeholder="e.g. RSSB-001234" /></div>
      <div class="form-field"><label>BSL No.</label><input id="am_bslno" placeholder="BSL number" /></div>
      <div class="form-field"><label>Full Name *</label><input id="am_name" placeholder="Full Name" /></div>
      <div class="form-field"><label>Mobile *</label><input id="am_mobile" placeholder="10-digit number" /></div>
      <div class="form-field"><label>Email</label><input id="am_email" type="email" placeholder="email@domain.com" /></div>
      <div class="form-field"><label>City</label><input id="am_city" placeholder="City" /></div>
      <div class="form-field"><label>State</label><input id="am_state" placeholder="State" /></div>
      <div class="form-field">
        <label>Record Status</label>
        <select id="am_status">
          <option value="Activated">Activated</option>
          <option value="Deactivated">Deactivated</option>
        </select>
      </div>
    </div>
    <div style="margin-top:var(--sp-lg);display:flex;gap:var(--sp-sm);justify-content:flex-end">
      <button class="btn btn-outline" onclick="closeForcedModal()">Cancel</button>
      <button id="addMemberSaveBtn" class="btn btn-saffron" onclick="saveNewMember()">Add Member</button>
    </div>
  `);
}

async function saveNewMember() {
  const uid    = document.getElementById('am_uid').value.trim();
  const name   = document.getElementById('am_name').value.trim();
  const mobile = document.getElementById('am_mobile').value.trim();
  if (!uid)    { showToast('UID is required!',    'error'); return; }
  if (!name)   { showToast('Name is required!',   'error'); return; }
  if (!mobile) { showToast('Mobile is required!', 'error'); return; }

  const btn = document.getElementById('addMemberSaveBtn');
  setButtonLoading(btn, true, 'Adding…');
  try {
    const u = getCurrentUser();
    const res = await fetch('/api/members', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-User': u ? `${u.username}(${u.role})` : 'anonymous' },
      body: JSON.stringify({
        uid,
        bslno:  document.getElementById('am_bslno').value.trim(),
        name,
        mobile,
        email:  document.getElementById('am_email').value.trim(),
        city:   document.getElementById('am_city').value.trim(),
        state:  document.getElementById('am_state').value.trim(),
        status: document.getElementById('am_status').value,
      })
    });
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      setButtonLoading(btn, false);
      showToast(data.error || 'Failed to add member.', 'error');
      return;
    }
    await reloadMembers();
    closeForcedModal();
    filterMembers();
    renderCache.delete('dashboard');
    showToast('New member added!', 'success');
  } catch(e) {
    setButtonLoading(btn, false);
    showToast('Failed: ' + e.message, 'error');
  }
}

function exportMembers() {
  // Wrap a value in quotes, escaping any internal quotes
  const esc = v => `"${String(v ?? '').replace(/"/g, '""')}"`;

  const COLS = [
    ['SL',                        m => m.sl],
    ['UID',                       m => m.uid],
    ['BSL',                       m => m.bslno],
    ['Name',                      m => m.name],
    ['Date of Birth',             m => m.dateOfBirth],
    ['Date of Reg. (Jigyasu)',    m => m.dateOfRegistration],
    ['Date of 1st Init.',         m => m.dateOfFirstInitiation],
    ['Date of 2nd Init.',         m => m.dateOfSecondInitiation],
    ['SN/EXT',                    m => m.snExt],
    ['Ashram',                    m => m.ashram],
    ['Branch ID Card',            m => m.branchIdCard],
    ['City',                      m => m.city],
    ['State',                     m => m.state],
    ['Pincode',                   m => m.pincode],
    ['Country',                   m => m.country],
    ['Mobile-1',                  m => m.mobile],
    ['Mobile-2',                  m => m.mobile2],
    ['Landline',                  m => m.landline],
    ['Office Phone',              m => m.officePhone],
    ['Email-1',                   m => m.email],
    ['Email-2',                   m => m.email2],
    ['Blood Group',               m => m.bloodGroup],
    ['Caste',                     m => m.caste],
    ['Nationality',               m => m.nationality],
    ['Qualification',             m => m.qualification],
    ['Occupation',                m => m.occupation],
    ['Designation',               m => m.designation],
    ['Organization',              m => m.organization],
    ['Profession',                m => m.profession],
    ['Profession Code',           m => m.professionCode],
    ['Comm. Grid Code',           m => m.commGridCode],
    ['Address Line 1',            m => m.addressLine1],
    ['Address Line 2',            m => m.addressLine2],
    ['Address Line 3',            m => m.addressLine3],
    ['Mahila Association',        m => m.mahila],
    ['Youth',                     m => m.youth],
    ['Associate Youth',           m => m.assocYouth],
    ['Jr Pre-Initiate',           m => m.jrPreInit],
    ['Sr Pre-Initiate',           m => m.srPreInit],
    ['CRC',                       m => m.crc],
    ['CCA',                       m => m.cca],
    ['Sant-Su',                   m => m.santSu],
    ['Nee First Name',            m => m.neeFirst],
    ['Nee Middle Name',           m => m.neeMiddle],
    ['Nee Last Name',             m => m.neeLast],
    ['Father Title',              m => m.fatherTitle],
    ['Father First Name',         m => m.fatherFirstName],
    ['Father Middle Name',        m => m.fatherMiddleName],
    ['Father Last Name',          m => m.fatherLastName],
    ['Father Branch',             m => m.fatherBranch],
    ['Father BSL',                m => m.fatherBslno],
    ['Father UID',                m => m.fatherUid],
    ['Father DOI',                m => m.fatherDoi],
    ['Father Phone',              m => m.fatherPhone],
    ['Father City',               m => m.fatherCity],
    ['Father State',              m => m.fatherState],
    ['Mother Title',              m => m.motherTitle],
    ['Mother First Name',         m => m.motherFirstName],
    ['Mother Middle Name',        m => m.motherMiddleName],
    ['Mother Last Name',          m => m.motherLastName],
    ['Mother Branch',             m => m.motherBranch],
    ['Mother BSL',                m => m.motherBslno],
    ['Mother UID',                m => m.motherUid],
    ['Mother DOI',                m => m.motherDoi],
    ['Mother Phone',              m => m.motherPhone],
    ['Mother City',               m => m.motherCity],
    ['Mother State',              m => m.motherState],
    ['Spouse Title',              m => m.spouseTitle],
    ['Spouse First Name',         m => m.spouseFirstName],
    ['Spouse Middle Name',        m => m.spouseMiddleName],
    ['Spouse Last Name',          m => m.spouseLastName],
    ['Spouse Branch',             m => m.spouseBranch],
    ['Spouse BSL',                m => m.spouseBslno],
    ['Spouse UID',                m => m.spouseUid],
    ['Spouse DOI',                m => m.spouseDoi],
    ['Spouse Phone',              m => m.spousePhone],
    ['Spouse City',               m => m.spouseCity],
    ['Spouse State',              m => m.spouseState],
    ['Ref-1 Name',                m => m.ref1Name],
    ['Ref-1 Address',             m => m.ref1Address],
    ['Ref-1 Email',               m => m.ref1Email],
    ['Ref-1 Phone',               m => m.ref1Phone],
    ['Ref-1 Branch',              m => m.ref1Branch],
    ['Ref-1 Relation',            m => m.ref1Relation],
    ['Ref-2 Name',                m => m.ref2Name],
    ['Ref-2 Address',             m => m.ref2Address],
    ['Ref-2 Email',               m => m.ref2Email],
    ['Ref-2 Phone',               m => m.ref2Phone],
    ['Ref-2 Branch',              m => m.ref2Branch],
    ['Ref-2 Relation',            m => m.ref2Relation],
    ['DOR Youth',                 m => m.dorYouth],
    ['DOI (New Initiate)',        m => m.dateOfInitiationNew],
    ['Date Transfer In',          m => m.dateTransferIn],
    ['Transfer From Branch',      m => m.transferFromBranch],
    ['Date Transfer Out',         m => m.dateTransferOut],
    ['Transfer To Branch',        m => m.transferToBranch],
    ['Date of Expire',            m => m.dateOfExpire],
    ['Record Status',             m => m.status],
  ];

  const header = COLS.map(([h]) => esc(h)).join(',');
  const rows   = membersData.map(m => COLS.map(([, fn]) => esc(fn(m))).join(','));
  const csv    = [header, ...rows].join('\n');

  const blob = new Blob(['\uFEFF' + csv, { type: 'text/csv;charset=utf-8;' }]);
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href = url; a.download = 'members.csv'; a.click();
  URL.revokeObjectURL(url);
  showToast(`Exported ${membersData.length} members as CSV!`, 'success');
}

// ── Get Form A (superadmin only) — mandatory columns, blanks become "N/A" ──
function getFormA() {
  if (!isSuperAdmin()) { showToast('Superadmin only', 'error'); return; }

  // Wrap a value in quotes, escaping internal quotes; blank/empty → "N/A"
  const esc = v => {
    const s = String(v ?? '').trim();
    return `"${(s === '' ? 'N/A' : s).replace(/"/g, '""')}"`;
  };
  const join = (...parts) => parts.map(p => (p ?? '').toString().trim()).filter(Boolean).join(' ');

  const COLS = [
    ['UID',                       m => m.uid],
    ['Name',                      m => m.name],
    ['Category',                  m => m.category],
    ['Gender',                    m => m.gender],
    ['Date of Birth',             m => m.dateOfBirth],
    ['Date of First Initiation',  m => m.dateOfFirstInitiation],
    ['Caste',                     m => m.caste],
    ['Nationality',               m => m.nationality],
    ['Qualification',             m => m.qualification],
    ['Occupation',                m => m.occupation],
    ['Address',                   m => join(m.addressLine1, m.addressLine2, m.addressLine3)],
    ['City',                      m => m.city],
    ['Pincode',                   m => m.pincode],
    ['State',                     m => m.state],
    ['Country',                   m => m.country],
    ['Mobile-1',                  m => m.mobile],
    ['Father Title',              m => m.fatherTitle],
    ['Father Full Name',          m => join(m.fatherFirstName, m.fatherMiddleName, m.fatherLastName)],
    ['Spouse Title',              m => m.spouseTitle],
    ['Spouse Full Name',          m => join(m.spouseFirstName, m.spouseMiddleName, m.spouseLastName)],
    ['Nee (Name)',                m => join(m.neeFirst, m.neeMiddle, m.neeLast)],
  ];

  const header = COLS.map(([h]) => esc(h)).join(',');
  const active = membersData.filter(m => (m.status || '').toLowerCase() !== 'deactivated');
  const rows   = active.map(m => COLS.map(([, fn]) => esc(fn(m))).join(','));
  const csv    = [header, ...rows].join('\r\n');

  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8;' });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href = url; a.download = 'form_a.csv'; a.click();
  URL.revokeObjectURL(url);
  const skipped = membersData.length - active.length;
  showToast(`Form A exported for ${active.length} members` + (skipped ? ` (${skipped} deactivated left out)` : '') + '!', 'success');
}

// ── Upload Members Excel/CSV ────────────────
function handleMembersUpload(event) {
  const file = event.target.files[0];
  if (!file) return;

  const status = document.getElementById('membersUploadStatus');
  const wrap   = document.getElementById('membersProgressWrap');
  const bar    = document.getElementById('membersProgressBar');
  const pct    = document.getElementById('membersProgressPct');
  const lbl    = document.getElementById('membersProgressLabel');

  // Reset UI
  if (status) status.textContent = '';
  if (wrap)   { wrap.style.display = 'block'; }
  if (bar)    { bar.style.width = '0%'; bar.style.background = 'var(--clr-saffron)'; }
  if (pct)    pct.textContent = '0%';
  if (lbl)    lbl.textContent = 'Uploading ' + file.name + '…';

  const formData = new FormData();
  formData.append('file', file);

  const xhr = new XMLHttpRequest();

  // Upload progress (browser → server)
  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const p = Math.round(e.loaded / e.total * 100);
      if (bar) bar.style.width = p + '%';
      if (pct) pct.textContent = p + '%';
      if (lbl) lbl.textContent = p < 100 ? 'Uploading…' : 'Processing on server…';
    }
  };

  xhr.onload = async () => {
    if (bar) { bar.style.width = '100%'; }
    if (pct) pct.textContent = '100%';
    try {
      const data = JSON.parse(xhr.responseText);
      if (xhr.status < 200 || xhr.status >= 300 || !data.ok) {
        const err = data.error || 'Upload failed';
        if (lbl)    lbl.textContent = 'Error';
        if (bar)    bar.style.background = 'var(--clr-red)';
        if (status) status.innerHTML = '<span style="color:var(--clr-red)">' + err + '</span>';
        showToast('Upload failed: ' + err, 'error');
        return;
      }
      if (lbl) lbl.textContent = 'Done!';
      if (bar) bar.style.background = 'var(--clr-green)';
      
      const sheetsInfo = data.sheets_processed ? ` (from: ${data.sheets_processed.join(', ')})` : '';
      const msg = data.inserted > 0 
        ? `${data.inserted} new, ${data.updated} updated${sheetsInfo}`
        : `${data.updated} members updated${sheetsInfo}`;
      showToast(`Processed ${data.count.toLocaleString()} records!`, 'success');
      if (status) status.innerHTML = `<span style="color:var(--clr-green)">${msg}</span>`;

      // Reload members data
      await reloadMembers();
      await reloadDashStats();
      renderCache.delete('dashboard');
      filterMembers();
    } catch (e) {
      if (status) status.innerHTML = '<span style="color:var(--clr-red)">Invalid server response.</span>';
    }
  };

  xhr.onerror = () => {
    if (bar)    bar.style.background = 'var(--clr-red)';
    if (status) status.innerHTML = '<span style="color:var(--clr-red)">Network error.</span>';
    showToast('Upload failed: network error', 'error');
  };

  xhr.open('POST', '/api/members/upload');
  const u = getCurrentUser();
  if (u) xhr.setRequestHeader('X-User', `${u.username}(${u.role})`);
  xhr.send(formData);
}

// ── Upload Superhumane Excel/CSV ────────────────
function handleSuperhumaneUpload(event) {
  const file = event.target.files[0];
  if (!file) return;

  const status = document.getElementById('shUploadStatus');
  const wrap   = document.getElementById('shProgressWrap');
  const bar    = document.getElementById('shProgressBar');
  const pct    = document.getElementById('shProgressPct');
  const lbl    = document.getElementById('shProgressLabel');

  // Reset UI
  if (status) status.textContent = '';
  if (wrap)   { wrap.style.display = 'block'; }
  if (bar)    { bar.style.width = '0%'; bar.style.background = 'var(--clr-saffron)'; }
  if (pct)    pct.textContent = '0%';
  if (lbl)    lbl.textContent = 'Uploading ' + file.name + '…';

  const formData = new FormData();
  formData.append('file', file);

  const xhr = new XMLHttpRequest();

  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const p = Math.round(e.loaded / e.total * 100);
      if (bar) bar.style.width = p + '%';
      if (pct) pct.textContent = p + '%';
      if (lbl) lbl.textContent = p < 100 ? 'Uploading…' : 'Processing on server…';
    }
  };

  xhr.onload = async () => {
    if (bar) { bar.style.width = '100%'; }
    if (pct) pct.textContent = '100%';
    try {
      const data = JSON.parse(xhr.responseText);
      if (xhr.status < 200 || xhr.status >= 300 || !data.ok) {
        const err = data.error || 'Upload failed';
        if (lbl)    lbl.textContent = 'Error';
        if (bar)    bar.style.background = 'var(--clr-red)';
        if (status) status.innerHTML = '<span style="color:var(--clr-red)">' + err + '</span>';
        showToast('Upload failed: ' + err, 'error');
        return;
      }
      if (lbl) lbl.textContent = 'Done!';
      if (bar) bar.style.background = 'var(--clr-green)';
      
      const msg = data.inserted > 0 
        ? `${data.inserted} new, ${data.updated} updated`
        : `${data.updated} children updated`;
      showToast(`Processed ${data.count.toLocaleString()} Superhumane records!`, 'success');
      if (status) status.innerHTML = `<span style="color:var(--clr-green)">${msg}</span>`;

      // Reload Superhumane data
      await reloadSuperhumane();
    } catch (e) {
      if (status) status.innerHTML = '<span style="color:var(--clr-red)">Invalid server response.</span>';
    }
  };

  xhr.onerror = () => {
    if (bar)    bar.style.background = 'var(--clr-red)';
    if (status) status.innerHTML = '<span style="color:var(--clr-red)">Network error.</span>';
    showToast('Upload failed: network error', 'error');
  };

  xhr.open('POST', '/api/superhumane/upload');
  const u = getCurrentUser();
  if (u) xhr.setRequestHeader('X-User', `${u.username}(${u.role})`);
  xhr.send(formData);
}

function modalField(label, value) {
  return `
    <div>
      <div style="font-size:0.75rem;font-weight:600;text-transform:uppercase;letter-spacing:0.05em;color:var(--txt-muted);margin-bottom:3px">${label}</div>
      <div style="font-size:0.9rem;color:var(--txt-primary)">${value || '—'}</div>
    </div>
  `;
}
