const sendLiberationMail = document.getElementById("sendLiberationMail");
if (sendLiberationMail) {
  const error = document.getElementById("liberationMailError");
  sendLiberationMail.addEventListener("click", (event) => {
    if (event.defaultPrevented) return;
    fetch(sendLiberationMail.dataset.url, { method: "POST" })
      .then((response) => {
        if (!response.ok) throw new Error("Liberation mail request failed");
        window.location.reload();
      })
      .catch(() => {
        error.textContent = sendLiberationMail.dataset.requestFailed;
        error.classList.remove("hidden");
      });
  });
}
