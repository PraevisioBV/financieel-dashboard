const q = new URLSearchParams(location.search);
const $ = (id) => document.getElementById(id);
const toon = (id, tekst) => { $(id).textContent = tekst; $(id).hidden = false; };

if (q.get("stap") === "code") {
  // password was correct; second step: code from the authenticator app
  $("pw-form").hidden = true;
  $("code-form").hidden = false;
  $("code").focus();
  if (q.get("fout") === "code") toon("code-err", "Deze code klopt niet of is al gebruikt. Wacht op de volgende code en probeer opnieuw.");
} else {
  const fout = q.get("fout");
  if (fout) {
    toon("err", fout === "geblokkeerd" ? "Te veel mislukte pogingen. Probeer het over 15 minuten opnieuw."
      : fout === "verlopen" ? "Dat duurde te lang. Meld je opnieuw aan."
      : "E-mailadres of wachtwoord is onjuist.");
  }
}
