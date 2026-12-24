/*
 * Signing in, the first account, and the account page.
 *
 * The session is a cookie this script cannot read, so nothing about it is
 * stored here: the page asks the API who is signed in.
 */

import { addPerson, changePassword, createFirstAccount, fetchMe, fetchPeople, signIn, signOut } from "../api.js";
import { byId, el, setBusy } from "../dom.js";
import { clearRecent } from "../sidebar.js";

const GATE_ID = "sign-in-gate";
// the API checks this too; here it only saves a round trip
const SHORTEST_PASSWORD = "10";

let fieldNumber = 0;

function field(label, props) {
  const id = `account-field-${(fieldNumber += 1)}`;
  const input = el("input", { id, ...props });

  return { input, node: el("div", { class: "field" }, el("label", { for: id }, label), input) };
}

const emailField = () => field("Email", { type: "email", autocomplete: "username", required: true });
const newPasswordField = (label = "Password") =>
  field(label, { type: "password", autocomplete: "new-password", minlength: SHORTEST_PASSWORD, maxlength: "200", required: true });
const passwordField = (label = "Password") =>
  field(label, { type: "password", autocomplete: "current-password", maxlength: "200", required: true });

/** A form that shows what went wrong under its fields, and what it is doing on its button. */
function accountForm({ fields, action, busy, submit, className = "" }) {
  const problem = el("p", { class: "form-error", role: "alert", hidden: true });
  const button = el("button", { class: "button primary", type: "submit" }, action);
  const form = el("form", { class: className }, fields.map((item) => item.node), problem, el("div", { class: "actions" }, button));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.hidden = true;
    setBusy(button, true, busy);
    try {
      await submit(form);
    } catch (error) {
      problem.textContent = error.message;
      problem.hidden = false;
    } finally {
      setBusy(button, false);
    }
  });

  return form;
}

/** Covers the page until somebody signs in. `first` asks for the administrator's account instead. */
export function askToSignIn(first) {
  if (byId(GATE_ID)) return;

  const email = emailField();
  const password = first ? newPasswordField("Password, at least 10 characters") : passwordField();

  const form = accountForm({
    fields: [email, password],
    action: first ? "Create account" : "Sign in",
    busy: first ? "Creating…" : "Signing in…",
    submit: async () => {
      await (first ? createFirstAccount : signIn)(email.input.value.trim(), password.input.value);
      // everything on the page was asked for by nobody; start again as somebody
      location.reload();
    },
  });

  const panel = el(
    "section",
    { class: "panel key-panel" },
    el("h2", {}, first ? "Create the first account" : "Sign in"),
    el(
      "p",
      { class: "muted" },
      first
        ? "It will be the administrator's: it sees every project, and creates the other accounts."
        : "You will see your own projects and reviews.",
    ),
    form,
  );

  document.body.append(el("div", { class: "key-gate", id: GATE_ID, role: "dialog", "aria-modal": "true", "aria-label": first ? "Create the first account" : "Sign in" }, panel));
  email.input.focus();
}

/** Who is signed in, in the top bar. */
export function showWhoIsIn(account) {
  byId("who").replaceChildren(el("a", { class: "button", href: "#/account" }, account.name || account.email));
}

async function leave() {
  await signOut();
  // the next person at this browser should not see the names of these contracts
  clearRecent();
  location.hash = "#/new";
  location.reload();
}

export async function showAccount() {
  let me;
  try {
    me = await fetchMe();
  } catch (error) {
    byId("main").replaceChildren(
      el("section", { class: "panel" }, el("h2", {}, "Your account"), el("p", { class: "form-error" }, error.message)),
    );
    return;
  }

  const current = passwordField("Current password");
  const fresh = newPasswordField("New password, at least 10 characters");

  byId("main").replaceChildren(
    el(
      "section",
      { class: "panel" },
      el(
        "div",
        { class: "section-head" },
        el("h2", {}, "Your account"),
        el("button", { class: "button", type: "button", onclick: leave }, "Sign out"),
      ),
      el("p", {}, me.email, me.is_admin ? el("span", { class: "muted" }, " · administrator") : null),
    ),
    el(
      "section",
      { class: "panel" },
      el("h3", {}, "Change your password"),
      el("p", { class: "muted small" }, "This signs you out everywhere, here too."),
      accountForm({
        fields: [current, fresh],
        action: "Change password",
        busy: "Changing…",
        submit: async () => {
          await changePassword(current.input.value, fresh.input.value);
          location.reload();
        },
      }),
    ),
    me.is_admin ? await peoplePanel() : "",
  );
}

async function peoplePanel() {
  const list = el("ul", { class: "people" });
  const refresh = async () => {
    const { people } = await fetchPeople();
    list.replaceChildren(
      ...people.map((person) => el("li", {}, person.email, person.is_admin ? el("span", { class: "muted" }, " · administrator") : null)),
    );
  };

  const email = emailField();
  email.input.setAttribute("autocomplete", "off");
  const password = newPasswordField("Their first password, at least 10 characters");

  const panel = el(
    "section",
    { class: "panel" },
    el("h3", {}, "People"),
    el("p", { class: "muted small" }, "Each sees only their own projects. Tell them their password yourself, and ask them to change it."),
    list,
    accountForm({
      fields: [email, password],
      action: "Add person",
      busy: "Adding…",
      submit: async (form) => {
        await addPerson(email.input.value.trim(), password.input.value);
        form.reset();
        await refresh();
      },
    }),
  );

  try {
    await refresh();
  } catch (error) {
    list.replaceChildren(el("li", { class: "form-error" }, error.message));
  }

  return panel;
}
