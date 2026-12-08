const meetingDate = document.getElementById("meeting_date");
const studyPeriodPreview = document.getElementById("sp-preview");

if (meetingDate && studyPeriodPreview) {
  meetingDate.addEventListener("change", () => {
    if (!meetingDate.value) {
      studyPeriodPreview.textContent =
        studyPeriodPreview.dataset.pickADate;
      return;
    }

    const url = new URL(meetingDate.dataset.inferUrl, window.location.origin);
    url.searchParams.set("date", meetingDate.value);
    fetch(url)
      .then((response) => {
        if (!response.ok) throw new Error("Study period request failed");
        return response.json();
      })
      .then((data) => {
        studyPeriodPreview.textContent =
          data.label || studyPeriodPreview.dataset.unknown;
      })
      .catch((error) => {
        console.error("Could not infer study period", error);
        studyPeriodPreview.textContent = studyPeriodPreview.dataset.unknown;
      });
  });
}
