const form = document.getElementById("uploadForm");
if (form) {
  const mode = form.dataset.uploadMode;
  const ownerSelect = form.querySelector('select[name="owner_id"]');
  const requirements = JSON.parse(form.dataset.requires);

  if (mode === "division") {
    const divisionSelect = form.querySelector(
      'select[name="division_document_subtype"]',
    );
    const warning = document.getElementById("division_requirement_warning");
    const progress = document.getElementById("division_requirement_progress");
    const uploadedTypes = JSON.parse(form.dataset.uploaded);

    function renderRequirementProgress(required) {
      progress.replaceChildren();
      if (!required) return;
      if (!required.length) {
        progress.textContent = form.dataset.noRequirements;
        return;
      }

      const heading = document.createElement("h2");
      heading.textContent = form.dataset.requirementTitle;
      const list = document.createElement("ul");
      for (const type of required) {
        const option = Array.from(divisionSelect.options).find(
          (candidate) => candidate.value === type,
        );
        const item = document.createElement("li");
        const uploaded = (uploadedTypes[ownerSelect.value] || []).includes(type);
        item.textContent = `${option?.dataset.label || type}: ${
          uploaded
            ? form.dataset.requirementUploaded
            : form.dataset.requirementMissing
        }`;
        list.append(item);
      }
      progress.append(heading, list);
    }

    function annotateDivisionOptions() {
      const required = ownerSelect.value
        ? requirements[ownerSelect.value] || []
        : null;
      divisionSelect
        .querySelectorAll('option:not([value=""])')
        .forEach((option) => {
          if (!option.dataset.label) {
            option.dataset.label = option.textContent.trim();
          }
          option.textContent =
            option.dataset.label +
            (required?.includes(option.value)
              ? form.dataset.requiredSuffix
              : "");
        });

      const showWarning =
        required !== null &&
        divisionSelect.value &&
        !required.includes(divisionSelect.value);
      warning.textContent = showWarning
        ? form.dataset.notRequiredWarning
        : "";
      warning.className = showWarning ? "flash flash-warning" : "hidden";
      renderRequirementProgress(required);
    }

    ownerSelect.addEventListener("change", annotateDivisionOptions);
    divisionSelect.addEventListener("change", annotateDivisionOptions);
    annotateDivisionOptions();
  }

  if (mode === "meeting") {
    const meetingSelect = form.querySelector(
      'select[name="meeting_document_subtype"]',
    );
    const ownerRolesBySubtype = JSON.parse(form.dataset.meetingOwnerRoles);

    function updateMeetingOptions() {
      const allowedForSelf = ["motion", "interpellation", "other"];
      const ownerRoles = ownerRolesBySubtype[meetingSelect.value];
      if (ownerRoles) {
        const selectedRole =
          ownerSelect.selectedOptions[0]?.dataset.groupName;
        if (!ownerRoles.includes(selectedRole)) {
          ownerSelect.value =
            ownerRoles.length === 1
              ? Array.from(ownerSelect.options).find(
                  (option) => option.dataset.groupName === ownerRoles[0],
                )?.value || ""
              : "";
        }
      }
      meetingSelect
        .querySelectorAll('option:not([value=""])')
        .forEach((option) => {
          option.hidden =
            ownerSelect.value === "self" &&
            !allowedForSelf.includes(option.value);
          if (option.hidden && option.selected) meetingSelect.value = "";
        });

      ownerSelect
        .querySelectorAll('option:not([value=""])')
        .forEach((option) => {
          option.disabled = Boolean(
            ownerRoles &&
              !ownerRoles.includes(option.dataset.groupName),
          );
          option.hidden = option.disabled;
        });
    }

    ownerSelect.addEventListener("change", updateMeetingOptions);
    meetingSelect.addEventListener("change", updateMeetingOptions);
    updateMeetingOptions();
  }

  const fileInput = document.getElementById("file");
  const fileSizeError = document.getElementById("fileSizeError");
  const maxFileSize = Number(form.dataset.maxFileSize);
  let submitApproved = false;

  form.addEventListener("submit", (event) => {
    const file = fileInput.files[0];
    if (file && file.size > maxFileSize) {
      event.preventDefault();
      fileSizeError.textContent = form.dataset.fileTooLargeMessage;
      fileSizeError.className = "flash flash-error";
      return;
    }
    if (submitApproved) return;

    event.preventDefault();
    const fields = new FormData(form);
    fields.delete("file");
    fetch(form.dataset.conflictCheckUrl, {
      method: "POST",
      body: new URLSearchParams(fields),
    })
      .then((response) => {
        if (!response.ok) throw new Error("Upload conflict check failed");
        return response.json();
      })
      .then((result) => {
        if (!result.conflict || window.confirm(form.dataset.replacePrompt)) {
          if (result.conflict) {
            const replacement = document.createElement("input");
            replacement.type = "hidden";
            replacement.name = "replace_document_id";
            replacement.value = result.document_id;
            form.appendChild(replacement);
          }
          submitApproved = true;
          form.submit();
        }
      })
      .catch(() => {
        fileSizeError.textContent = form.dataset.uploadCheckFailedMessage;
        fileSizeError.className = "flash flash-error";
      });
  });
}
