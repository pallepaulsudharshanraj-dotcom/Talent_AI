document.addEventListener("DOMContentLoaded", () => {
  const dropZone = document.getElementById("upload-zone");
  const fileInput = document.getElementById("resume-input");
  const fileLabel = document.getElementById("selected-filename");

  if (dropZone && fileInput) {
    ["dragenter", "dragover"].forEach((evt) => {
      dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
      });
    });

    ["dragleave", "drop"].forEach((evt) => {
      dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
      });
    });

    dropZone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files.length > 0) {
        fileInput.files = e.dataTransfer.files;
        if (fileLabel) {
          fileLabel.textContent = e.dataTransfer.files[0].name;
        }
      }
    });

    fileInput.addEventListener("change", () => {
      if (fileLabel && fileInput.files.length > 0) {
        fileLabel.textContent = fileInput.files[0].name;
      }
    });
  }
});
