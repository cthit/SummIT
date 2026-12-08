const form = document.getElementById("uploadForm");
if (form) {
  const requirements = JSON.parse(form.dataset.requires);
  const ownerSelect = form.querySelector('select[name="owner_id"]');
  const meetingRadio = form.querySelector(
    'input[name="document_type"][value="meeting"]',
  );
  const divisionRadio = form.querySelector(
    'input[name="document_type"][value="division"]',
  );
  const liberationRadio = form.querySelector(
    'input[name="document_type"][value="liberation"]',
  );
  const meetingSelect = form.querySelector(
    'select[name="meeting_document_subtype"]',
  );
  const divisionSelect = form.querySelector(
    'select[name="division_document_subtype"]',
  );
  const liberationSelect = form.querySelector(
    'select[name="liberation_document_subtype"]',
  );
  const liberationGroupSelect = form.querySelector(
    'select[name="liberation_group_name"]',
  );
  const meetingSubtype = document.getElementById("meeting_subtype");
  const divisionSubtype = document.getElementById("division_subtype");
  const liberationSubtype = document.getElementById("liberation_subtype");
  const divisionOption = document.getElementById("division_option");
  const liberationOption = document.getElementById("liberation_option");
  const warning = document.getElementById("division_requirement_warning");

  function requiredTypesForOwner() {
    if (!ownerSelect.value || ownerSelect.value === "self") return null;
    return requirements[ownerSelect.value] || [];
  }

  function updateDivisionWarning() {
    const required = requiredTypesForOwner();
    const show =
      divisionRadio.checked &&
      required !== null &&
      divisionSelect.value &&
      !required.includes(divisionSelect.value);
    if (show) {
      warning.textContent = form.dataset.notRequiredWarning;
      warning.className = "flash flash-warning";
    } else {
      warning.textContent = "";
      warning.className = "hidden";
    }
  }

  function annotateDivisionOptions() {
    const required = requiredTypesForOwner();
    divisionSelect
      .querySelectorAll('option:not([value=""])')
      .forEach((option) => {
        if (!option.dataset.label) {
          option.dataset.label = option.textContent.trim();
        }
        const isRequired = required && required.includes(option.value);
        option.textContent =
          option.dataset.label +
          (isRequired ? form.dataset.requiredSuffix : "");
      });
    updateDivisionWarning();
  }

  function filterMeetingSubtypes(isSelf) {
    meetingSelect
      .querySelectorAll('option:not([value=""])')
      .forEach((option) => {
        option.style.display =
          !isSelf || option.value === "motion" || option.value === "other"
            ? "block"
            : "none";
      });
  }

  function updateDocumentTypeOptions() {
    const isSelf = ownerSelect.value === "self";
    divisionOption.style.display = isSelf ? "none" : "block";
    liberationOption.style.display = isSelf ? "none" : "block";
    divisionRadio.required = !isSelf;
    liberationRadio.required = !isSelf;
    if (isSelf) {
      divisionRadio.checked = false;
      liberationRadio.checked = false;
    }
    filterMeetingSubtypes(isSelf);
    annotateDivisionOptions();
    toggleDocumentSubtype();
  }

  function toggleDocumentSubtype() {
    meetingSubtype.style.display = meetingRadio.checked ? "block" : "none";
    divisionSubtype.style.display = divisionRadio.checked ? "block" : "none";
    liberationSubtype.style.display = liberationRadio.checked ? "block" : "none";
    meetingSelect.required = meetingRadio.checked;
    divisionSelect.required = divisionRadio.checked;
    liberationSelect.required = liberationRadio.checked;
    liberationGroupSelect.required = liberationRadio.checked;
    updateDivisionWarning();
  }

  ownerSelect.addEventListener("change", updateDocumentTypeOptions);
  form
    .querySelectorAll('input[name="document_type"]')
    .forEach((radio) => radio.addEventListener("change", toggleDocumentSubtype));
  divisionSelect.addEventListener("change", updateDivisionWarning);

  form.reset();
  updateDocumentTypeOptions();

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
