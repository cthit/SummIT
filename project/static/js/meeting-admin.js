const admin = document.getElementById("meetingAdmin");
if (admin) {
  const meetingSelect = document.getElementById("meetingSelect");
  const requirementsContainer = document.getElementById(
    "requirementsContainer",
  );
  const requirementsTable = document.getElementById("requirementsTable");
  const error = document.getElementById("meetingAdminError");
  let currentMeetingId = "";

  function meetingUrl(template, meetingId) {
    return template.replace(/\/0$/, `/${encodeURIComponent(meetingId)}`);
  }

  function showError() {
    error.textContent = admin.dataset.requestFailed;
    error.classList.remove("hidden");
  }

  function appendCell(row, tag, text) {
    const cell = document.createElement(tag);
    cell.textContent = text;
    row.appendChild(cell);
    return cell;
  }

  function renderRequirements(data) {
    const table = document.createElement("table");
    table.className = "requirements-table";
    const head = table.createTHead().insertRow();
    appendCell(head, "th", admin.dataset.groupLabel);
    data.doc_types.forEach((docType) => appendCell(head, "th", docType[1]));

    const body = table.createTBody();
    data.groups.forEach((group) => {
      const row = body.insertRow();
      const name = appendCell(row, "td", group.pretty_name);
      const strong = document.createElement("strong");
      strong.textContent = name.textContent;
      name.replaceChildren(strong);
      data.doc_types.forEach((docType) => {
        const cell = appendCell(row, "td", "");
        if ((data.requires[group.id] || []).includes(docType[0])) {
          cell.textContent = "✓";
        }
      });
    });
    requirementsTable.replaceChildren(table);
  }

  meetingSelect.addEventListener("change", () => {
    currentMeetingId = meetingSelect.value;
    error.classList.add("hidden");
    if (!currentMeetingId) {
      requirementsContainer.classList.add("hidden");
      return;
    }
    fetch(meetingUrl(admin.dataset.requirementsUrl, currentMeetingId))
      .then((response) => {
        if (!response.ok) throw new Error("Meeting requirements request failed");
        return response.json();
      })
      .then((data) => {
        renderRequirements(data);
        requirementsContainer.classList.remove("hidden");
      })
      .catch(showError);
  });

  if (meetingSelect.value) {
    meetingSelect.dispatchEvent(new Event("change"));
  }

  admin.addEventListener("click", (event) => {
    if (event.defaultPrevented || !(event.target instanceof Element)) return;
    const button = event.target.closest("[data-action]");
    if (!button || !currentMeetingId) return;
    const action = button.dataset.action;
    const urls = {
      download: admin.dataset.downloadUrl,
      edit: admin.dataset.manageUrl,
      delete: admin.dataset.deleteUrl,
    };
    if (urls[action]) {
      window.location.href = meetingUrl(urls[action], currentMeetingId);
    } else if (action === "announce") {
      fetch(meetingUrl(admin.dataset.sendMailUrl, currentMeetingId), {
        method: "POST",
      })
        .then((response) => {
          if (!response.ok) throw new Error("Announcement request failed");
          window.location.reload();
        })
        .catch(showError);
    }
  });
}
