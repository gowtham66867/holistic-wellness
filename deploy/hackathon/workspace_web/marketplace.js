"use strict";

const MARKET_SPORTS = ["tennis", "gym", "chess", "basketball", "football"];
const MARKET_COUNTRIES = { IN: ["India", "INR", "razorpay"], US: ["United States", "USD", "stripe"],
  GB: ["United Kingdom", "GBP", "stripe"], CA: ["Canada", "CAD", "stripe"],
  AU: ["Australia", "AUD", "stripe"], SG: ["Singapore", "SGD", "stripe"],
  DE: ["Germany", "EUR", "stripe"], FR: ["France", "EUR", "stripe"],
  AE: ["United Arab Emirates", "AED", "stripe"] };

function marketMoney(minor, currency) {
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(minor / 100); }
  catch { return `${currency} ${(minor / 100).toFixed(2)}`; }
}
function marketSport(value) { return value === "gym" ? "Gym & fitness" : value[0].toUpperCase() + value.slice(1); }
function marketOptions(items, selected) {
  return items.map(([value, label]) => `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
}
function marketQuote(item, isCoach = false) {
  const rate = item.coach_rate_minor ?? item.rate_minor;
  return `<div class="quote-line"><span>Coach-set session rate</span><strong>${marketMoney(rate, item.currency)}</strong></div>
    <div class="quote-line"><span>Platform fee · pilot</span><span>${marketMoney(item.platform_fee_minor, item.currency)}</span></div>
    <div class="quote-line total"><span>${isCoach ? "Coach's quoted pay" : "Quoted total"}</span><strong>${marketMoney(isCoach ? rate : rate + item.platform_fee_minor, item.currency)}</strong></div>
    <p class="small muted">${esc(item.payment_provider === "razorpay" ? "Razorpay · India" : "Stripe · supported country outside India")} planned. No payment collected or payout made. This is an enquiry, not a confirmed booking.</p>`;
}

function publicListingCard(listing) {
  const place = [listing.city, MARKET_COUNTRIES[listing.country]?.[0] || listing.country].filter(Boolean).join(", ");
  return `<article class="public-listing"><div class="public-listing-top"><span class="discipline-label">${esc(marketSport(listing.discipline))}</span><span class="small muted">${listing.duration_minutes} min · ${esc(listing.location_mode.replace("_", " "))}</span></div>
    <h3>${esc(listing.coach_name)}</h3><p class="small muted">${esc(place)} · ${esc(listing.languages)}</p>
    <p>${esc(listing.bio)}</p>${listing.qualification_summary ? `<p class="small muted">Coach-listed background: ${esc(listing.qualification_summary)}</p>` : ""}
    <div class="public-listing-bottom"><div><span class="small muted">Coach-set session quote</span><strong>${marketMoney(listing.rate_minor, listing.currency)}</strong></div><button class="btn btn-primary" type="button" data-public-enquire="${esc(listing.id)}">Request a session</button></div></article>`;
}

async function publicDirectoryPage() {
  document.body.classList.remove("public-today");
  render(loading());
  try {
    const result = await api("/marketplace/public/listings");
    render(`<section class="discovery-hero"><div class="discovery-hero-inner"><span class="hero-kicker">Aayu coaching</span><h1>Find your coach</h1><p>Tennis, fitness, chess, basketball and football. Discover a coach who fits your goals and your schedule.</p><button class="btn hero-action" id="exploreCoaches" type="button">Explore coaches</button></div></section>
      <section class="discovery-body" aria-labelledby="discoverTitle"><div class="discovery-heading"><div><span class="eyebrow">Coach discovery</span><h2 id="discoverTitle">Explore coaching</h2><p class="muted">Coach-set rates are quotes. Enquiries are not bookings, and no payment is collected here.</p></div><a class="btn" href="#/today">Try a daily check-in</a></div>
      <form id="discoveryFilters" class="discovery-filters" role="search"><label>Discipline<select name="discipline"><option value="">All disciplines</option>${marketOptions(MARKET_SPORTS.map(s => [s, marketSport(s)]))}</select></label>
      <label>Country<select name="country"><option value="">All countries</option>${marketOptions(Object.entries(MARKET_COUNTRIES).map(([code, value]) => [code, value[0]]))}</select></label>
      <label>Coach, city or language<input type="text" name="q" maxlength="80" placeholder="Search listings"></label><button class="btn btn-primary" type="submit">Search</button></form>
      <div id="publicDirectoryStatus" class="small muted" role="status"></div><div id="publicListings" class="public-listings"></div>
      <p class="directory-footnote">Profiles and backgrounds are supplied by coaches and are not independently verified. Adults can send a session enquiry after signing in; no checkout or payout is live in this pilot.</p></section>`);
    const form = $("#discoveryFilters");
    $("#exploreCoaches").addEventListener("click", () => form.scrollIntoView({ behavior: "smooth", block: "start" }));
    const show = data => {
      $("#publicDirectoryStatus").textContent = `${data.listings.length} ${data.listings.length === 1 ? "listing" : "listings"} shown`;
      $("#publicListings").innerHTML = data.listings.length ? data.listings.map(publicListingCard).join("") : `<div class="directory-empty"><h3>No coaches match yet</h3><p class="muted">Try another discipline or location. Real coach profiles appear here when they are published and accepting enquiries.</p></div>`;
      document.querySelectorAll("[data-public-enquire]").forEach(button => button.addEventListener("click", () => {
        if (!$("#googleBtn").hidden) $("#googleBtn").click();
        else toast("Account sign-in is unavailable right now. No enquiry was sent.");
      }));
    };
    show(result);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const params = new URLSearchParams(new FormData(form));
      const button = form.querySelector("button"); button.disabled = true;
      try { show(await api(`/marketplace/public/listings?${params}`)); }
      catch (error) { $("#publicDirectoryStatus").textContent = error.message; }
      finally { button.disabled = false; }
    });
    form.querySelectorAll("select").forEach(select => select.addEventListener("change", () => form.requestSubmit()));
  } catch (error) { render(errorBox(error)); }
}

async function marketplaceClientPage() {
  render(loading());
  try {
    const [{ listings }, { enquiries }] = await Promise.all([
      api("/marketplace/listings"), api("/marketplace/client/enquiries")]);
    render(`<div class="page-head"><div><h1>Find a coach</h1><p class="muted">Tennis, fitness, chess, basketball and football</p></div></div>
      <section class="notice notice-info"><strong>Coaching pilot</strong>Profiles are coach-listed and credentials have not been independently verified. Session requests do not collect payment or confirm a booking.</section>
      <section class="panel"><h2>Explore coaches</h2><div class="fields"><label>Discipline<select id="marketSportFilter"><option value="">All disciplines</option>${marketOptions(MARKET_SPORTS.map(s => [s, marketSport(s)]))}</select></label>
      <label>Location or name<input type="text" id="marketTextFilter" maxlength="80" placeholder="Search city, country or coach"></label></div>
      <div class="marketplace-list" id="marketListings">${listings.length ? listings.map(l => `<article data-sport="${l.discipline}" data-search="${esc(`${l.coach_name} ${l.city || ""} ${MARKET_COUNTRIES[l.country]?.[0] || ""}`.toLowerCase())}">
        <div class="page-head"><div><h3>${esc(l.coach_name)} · ${esc(marketSport(l.discipline))}</h3><p class="small muted">${esc(l.location_mode.replace("_", " "))}${l.city ? " · " + esc(l.city) : ""} · ${esc(MARKET_COUNTRIES[l.country]?.[0] || l.country)} · ${esc(l.languages)}</p></div><span class="tag">${l.duration_minutes} min</span></div>
        <p>${esc(l.bio)}</p>${l.qualification_summary ? `<p class="small muted">Coach-listed background: ${esc(l.qualification_summary)}</p>` : ""}
        ${marketQuote(l)}<details><summary>Request a session</summary><form data-listing="${l.id}" class="stack"><label>Preferred date and time<input type="datetime-local" name="preferred_at" required></label><label>What would you like to work on?<textarea name="note" maxlength="600" placeholder="A goal or question for the coach"></textarea></label><button class="btn btn-primary">Send enquiry</button></form></details></article>`).join("") : '<p class="muted">No coaches have published a listing yet.</p>'}</div><p id="marketNoMatch" class="muted" hidden>No coaches match those filters.</p></section>
      <section class="panel"><h2>My session enquiries</h2>${enquiries.length ? `<div class="marketplace-list">${enquiries.map(e => `<article><div class="page-head"><h3>${esc(e.coach_name)} · ${esc(marketSport(e.discipline))}</h3><span class="tag">${esc(e.status)}</span></div><p class="small muted">Preferred: ${fmtTime(e.preferred_at)}</p>${e.note ? `<p>Your note: ${esc(e.note)}</p>` : ""}${e.coach_response ? `<p><strong>Coach reply</strong><br>${esc(e.coach_response)}</p>` : ""}${marketQuote(e)}${e.status !== "closed" ? `<button class="btn" data-close-enquiry="${e.id}">Close enquiry</button>` : ""}</article>`).join("")}</div>` : '<p class="muted">No enquiries yet.</p>'}</section>`);
    const filter = () => {
      const sport = $("#marketSportFilter").value;
      const search = $("#marketTextFilter").value.trim().toLowerCase();
      let count = 0;
      document.querySelectorAll("#marketListings article").forEach(article => {
        const show = (!sport || article.dataset.sport === sport) && article.dataset.search.includes(search);
        article.hidden = !show; if (show) count++;
      });
      $("#marketNoMatch").hidden = !listings.length || count > 0;
    };
    $("#marketSportFilter").addEventListener("change", filter);
    $("#marketTextFilter").addEventListener("input", filter);
    document.querySelectorAll("form[data-listing]").forEach(form => form.addEventListener("submit", async event => {
      event.preventDefault();
      const button = $("button", form); button.disabled = true;
      try {
        await api("/marketplace/client/enquiries", { method: "POST", body: {
          listing_id: form.dataset.listing,
          preferred_at: new Date(form.elements.namedItem("preferred_at").value).toISOString(),
          note: form.elements.namedItem("note").value || null } });
        toast("Enquiry sent. No payment was taken."); await marketplaceClientPage();
      } catch (error) { toast(error.message); button.disabled = false; }
    }));
    document.querySelectorAll("[data-close-enquiry]").forEach(button => button.addEventListener("click", async () => {
      try { await api(`/marketplace/client/enquiries/${button.dataset.closeEnquiry}/close`, { method: "PUT" }); await marketplaceClientPage(); }
      catch (error) { toast(error.message); }
    }));
  } catch (error) { render(errorBox(error)); }
}

async function marketplaceCoachPage() {
  render(loading());
  try {
    const [{ listings }, { enquiries }] = await Promise.all([
      api("/marketplace/coach/listings"), api("/marketplace/coach/enquiries")]);
    const sportOptions = MARKET_SPORTS.map(s => [s, marketSport(s)]);
    render(`<div class="page-head"><div><h1>Coach marketplace</h1><p class="muted">Publish your offer and answer session enquiries</p></div></div>
      <div class="notice notice-info"><strong>Pilot enquiries only</strong>There is no checkout, confirmed booking, or coach payout. Your quoted rate is shown to players without a platform deduction.</div>
      <section class="panel"><h2>My coaching listing</h2><form id="marketListingForm" class="stack"><div class="fields">
        <label>Discipline<select name="discipline">${marketOptions(sportOptions)}</select></label>
        <label>Coach's country<select name="country">${marketOptions(Object.entries(MARKET_COUNTRIES).map(([code, v]) => [code, v[0]]))}</select></label>
        <label>Planned payment provider<select name="payment_provider"><option value="razorpay">Razorpay</option><option value="stripe">Stripe</option></select></label>
        <label>Format<select name="location_mode"><option value="online">Online</option><option value="in_person">In person</option><option value="both">Both</option></select></label>
        <label>City<input name="city" type="text" maxlength="80" placeholder="Required for in-person"></label>
        <label>Languages<input name="languages" type="text" required maxlength="120" placeholder="e.g. English, Hindi"></label>
        <label>Session length<select name="duration_minutes">${marketOptions([30,45,60,90].map(n => [String(n), `${n} minutes`]))}</select></label>
        <label>Coach-set rate <span id="marketCurrency">(INR)</span><input name="rate" type="number" min="1" max="500000" step="0.01" required></label></div>
        <label>About your coaching<textarea name="bio" required minlength="20" maxlength="1000" placeholder="Who do you help, and what happens in a session?"></textarea></label>
        <label class="row"><input type="checkbox" name="published"> Publish this listing</label>
        <p class="small muted">India routes to Razorpay; supported countries outside India route to Stripe. Provider selection is validated. Payment collection remains off in this pilot.</p>
        <button class="btn btn-primary">Save listing</button></form></section>
      <section class="panel"><h2>Enquiries</h2>${enquiries.length ? `<div class="marketplace-list">${enquiries.map(e => `<article><div class="page-head"><h3>${esc(e.client_ref)} · ${esc(marketSport(e.discipline))}</h3><span class="tag">${esc(e.status)}</span></div><p>Preferred: ${fmtTime(e.preferred_at)}</p>${e.note ? `<p>Player's goal: ${esc(e.note)}</p>` : ""}${marketQuote(e, true)}${e.coach_response ? `<p><strong>Your reply</strong><br>${esc(e.coach_response)}</p>` : ""}${e.status === "requested" ? `<form data-enquiry="${e.id}" class="stack"><label>Reply<textarea name="response" required minlength="2" maxlength="600" placeholder="Suggest a time or ask a question; this does not confirm a booking."></textarea></label><div class="row"><button class="btn btn-primary" name="decision" value="responded">Send reply</button><button class="btn" name="decision" value="declined">Decline</button></div></form>` : ""}</article>`).join("")}</div>` : '<p class="muted">No session enquiries yet.</p>'}</section>`);
    const form = $("#marketListingForm");
    const field = name => form.elements.namedItem(name);
    const load = () => {
      const listing = listings.find(l => l.discipline === field("discipline").value);
      field("bio").value = listing?.bio || "";
      field("location_mode").value = listing?.location_mode || "online";
      field("city").value = listing?.city || "";
      field("country").value = listing?.country || "IN";
      field("languages").value = listing?.languages || "";
      field("duration_minutes").value = String(listing?.duration_minutes || 60);
      field("rate").value = listing ? (listing.rate_minor / 100).toFixed(2) : "";
      field("published").checked = !!listing?.published;
      field("payment_provider").value = listing?.payment_provider || MARKET_COUNTRIES[field("country").value][2];
      $("#marketCurrency").textContent = `(${MARKET_COUNTRIES[field("country").value][1]})`;
    };
    field("discipline").addEventListener("change", load); load();
    field("country").addEventListener("change", () => {
      field("payment_provider").value = MARKET_COUNTRIES[field("country").value][2];
      $("#marketCurrency").textContent = `(${MARKET_COUNTRIES[field("country").value][1]})`;
    });
    form.addEventListener("submit", async event => {
      event.preventDefault(); const button = $("button", form); button.disabled = true;
      try {
        await api(`/marketplace/coach/listings/${field("discipline").value}`, { method: "PUT", body: {
          bio: field("bio").value, location_mode: field("location_mode").value,
          city: field("city").value || null, country: field("country").value,
          languages: field("languages").value, duration_minutes: Number(field("duration_minutes").value),
          rate_minor: Math.round(Number(field("rate").value) * 100),
          payment_provider: field("payment_provider").value, published: field("published").checked } });
        toast("Listing saved."); await marketplaceCoachPage();
      } catch (error) { toast(error.message); button.disabled = false; }
    });
    document.querySelectorAll("form[data-enquiry]").forEach(reply => reply.addEventListener("submit", async event => {
      event.preventDefault(); const button = event.submitter; button.disabled = true;
      try {
        await api(`/marketplace/coach/enquiries/${reply.dataset.enquiry}/reply`, { method: "PUT", body: {
          decision: button.value, response: reply.elements.namedItem("response").value } });
        await marketplaceCoachPage();
      } catch (error) { toast(error.message); button.disabled = false; }
    }));
  } catch (error) { render(errorBox(error)); }
}
