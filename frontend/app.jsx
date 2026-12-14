import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CalendarDays,
  Check,
  ChefHat,
  ChevronDown,
  CircleAlert,
  Clock3,
  CookingPot,
  Leaf,
  LoaderCircle,
  Pencil,
  Plus,
  RotateCw,
  ShoppingBasket,
  Sparkles,
  Sprout,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import './styles.css';

const sessionKey = 'thyme.session';
const empty = { name: '', quantity: '1', unit: 'pieces', expiry_date: '' };
const dayString = (d = new Date()) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const shortDate = (value) =>
  new Date(value + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
const recipeTimestamp = new Intl.DateTimeFormat('en-US', {
  dateStyle: 'medium',
  timeStyle: 'medium',
});
const daysLeft = (item, today) =>
  item.expiry_date ? (Date.parse(item.expiry_date) - Date.parse(today)) / 86_400_000 : null;
const isDueSoon = (days) => days !== null && days >= 0 && days <= 3;

function expiryBadge(days) {
  if (days === null) return { label: 'No date', style: 'missing' };
  if (days < 0) return { label: 'Past date', style: 'past' };
  if (days === 0) return { label: 'Due today', style: 'soon' };
  if (days === 1) return { label: 'Tomorrow', style: 'soon' };
  return { label: `In ${days} days`, style: isDueSoon(days) ? 'soon' : '' };
}

const amount = ({ quantity, unit }) => {
  const singular = { pieces: 'piece', slices: 'slice', cups: 'cup' };
  return quantity + ' ' + (quantity === 1 && Object.hasOwn(singular, unit) ? singular[unit] : unit);
};

async function api(path, method = 'GET', body, id = localStorage.getItem(sessionKey)) {
  const headers = {};
  if (id) headers['X-Session-ID'] = id;
  if (body) headers['Content-Type'] = 'application/json';
  const r = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 204) return;
  const data = await r.json();
  if (!r.ok) {
    const message = Array.isArray(data.detail) ? data.detail[0].msg : data.detail;
    throw Object.assign(new Error(message || 'Please try again.'), { status: r.status });
  }
  return data;
}

function PantryForm({ save, edit, reset, busy }) {
  const [form, setForm] = useState(empty);
  const name = useRef(null);
  useEffect(() => {
    setForm(
      edit
        ? {
            name: edit.name,
            quantity: String(edit.quantity),
            unit: edit.unit,
            expiry_date: edit.expiry_date || '',
          }
        : empty
    );
    if (edit) name.current.focus();
  }, [edit]);
  function input(key) {
    return { value: form[key], onChange: (e) => setForm({ ...form, [key]: e.target.value }) };
  }
  async function submit(e) {
    e.preventDefault();
    const body = {
      ...form,
      quantity: Number(form.quantity),
      expiry_date: form.expiry_date || null,
    };
    if (edit && edit.name === body.name && edit.expiry_date === body.expiry_date)
      delete body.expiry_date;
    if (await save(body)) {
      setForm(empty);
      name.current.focus();
    }
  }
  return (
    <form className="card add" onSubmit={submit}>
      <div className="row">
        <h2>{edit ? 'Edit ingredient' : 'Add ingredient'}</h2>
        {edit && (
          <button type="button" className="icon" aria-label="Cancel edit" onClick={reset}>
            <X />
          </button>
        )}
      </div>
      <label>
        Ingredient
        <input ref={name} required placeholder="e.g. Tomatoes" {...input('name')} />
      </label>
      <div className="pair">
        <label>
          Quantity
          <input required type="number" min="0" step="any" {...input('quantity')} />
        </label>
        <label>
          Unit
          <input required list="units" {...input('unit')} />
        </label>
        <datalist id="units">
          {['pieces', 'g', 'kg', 'ml', 'L', 'slices', 'cups', 'tbsp', 'tsp', 'oz', 'lb'].map(
            (u) => (
              <option key={u}>{u}</option>
            )
          )}
        </datalist>
      </div>
      <label>
        Expiry date <span className="sub">(optional)</span>
        <input type="date" {...input('expiry_date')} />
      </label>
      <small>
        Leave blank to estimate from purchase. New ingredient searches use OpenRouter credits.
      </small>
      <button
        className="primary"
        disabled={busy || !form.name.trim() || !(Number(form.quantity) > 0) || !form.unit.trim()}
      >
        {edit ? <Check /> : <Plus />}
        {edit ? 'Save changes' : 'Add to pantry'}
      </button>
    </form>
  );
}

const displayDate = (value) =>
  new Date(value + 'T12:00:00').toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });

function ExpiryLookup({ item, today, busy, confirmEstimate, edit }) {
  const [purchased, setPurchased] = useState(today);
  const [estimate, setEstimate] = useState(null);
  const [lookupError, setLookupError] = useState('');
  useEffect(() => {
    if (!purchased || purchased > today) return;
    let current = true;
    setLookupError('');
    setEstimate(null);
    api('/pantry/' + item.id + '/estimate', 'POST', { purchase_date: purchased })
      .then((result) => {
        if (!current) return;
        setEstimate(result);
        if (!result) setLookupError('No source found for a general estimate.');
      })
      .catch(() => {
        if (current) setLookupError('Web search unavailable.');
      });
    return () => {
      current = false;
    };
  }, [item.id, purchased, today]);
  return (
    <div className="purchase">
      <label>
        Purchased on
        <input
          type="date"
          max={today}
          value={purchased}
          disabled={busy}
          onChange={(e) => {
            setEstimate(null);
            setPurchased(e.target.value);
          }}
        />
      </label>
      <div aria-live="polite">
        {!purchased || purchased > today ? (
          <small>Choose a purchase date up to today.</small>
        ) : estimate ? (
          <>
            <small>
              {estimate.guidance}{' '}
              <a target="_blank" rel="noreferrer" href={estimate.source}>
                Source
              </a>
            </small>
            <div className="proposal">
              Suggested expiry <b>{displayDate(estimate.estimated_date)}</b>
              {estimate.estimated_date < today && <span className="pill past">Past date</span>}
              <button
                className="text"
                disabled={busy}
                onClick={() => confirmEstimate(item, estimate)}
              >
                <Check />
                Confirm
              </button>
            </div>
          </>
        ) : (
          <small>
            {lookupError || 'Looking up a general estimate…'}{' '}
            {lookupError && (
              <button className="text" disabled={busy} onClick={() => edit(item)}>
                Enter expiry date
              </button>
            )}
          </small>
        )}
      </div>
    </div>
  );
}

function Inventory({ items, today, edit, remove, busy, confirmEstimate, pending }) {
  const [filter, setFilter] = useState('All');
  const shown = items.filter((item) => {
    if (filter === 'Due soon') return isDueSoon(daysLeft(item, today));
    if (filter === 'No date') return !item.expiry_date;
    return true;
  });
  return (
    <section className="card inventory">
      <div className="row wrap">
        <h2>
          On hand <span className="count">{items.length}</span>
        </h2>
        <div className="filters">
          {['All', 'Due soon', 'No date'].map((f) => (
            <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {f}
            </button>
          ))}
        </div>
      </div>
      {!shown.length && (
        <div className="empty">
          <span className="empty-icon">
            <ShoppingBasket />
          </span>
          <h3>{items.length ? 'Nothing in this view' : 'Your pantry is empty'}</h3>
          <p>
            {items.length
              ? 'Select All to see every ingredient.'
              : 'Add your first ingredient to start tracking what to use next.'}
          </p>
        </div>
      )}
      {shown.map((item) => {
        const days = daysLeft(item, today);
        const { label, style } = expiryBadge(days);
        return (
          <div className="item" key={item.id}>
            <div className="grow">
              <strong>{item.name}</strong>
              <small>{amount(item)}</small>
              {days === null && !pending && (
                <ExpiryLookup
                  key={item.updated_at}
                  item={item}
                  today={today}
                  busy={busy}
                  confirmEstimate={confirmEstimate}
                  edit={edit}
                />
              )}
            </div>
            <div className="dates">
              <span className={'pill ' + style}>{label}</span>
              {item.expiry_date && (
                <small title={item.expiry_date}>
                  {item.estimate ? 'Est. ' : ''}
                  {shortDate(item.expiry_date)}
                </small>
              )}
              {item.estimate && (
                <a
                  href={item.estimate.source}
                  title={item.estimate.guidance}
                  target="_blank"
                  rel="noreferrer"
                >
                  Source
                </a>
              )}
            </div>
            <button
              className="icon"
              disabled={busy}
              onClick={() => edit(item)}
              aria-label={'Edit ' + item.name}
            >
              <Pencil />
            </button>
            <button
              className="icon danger"
              disabled={busy}
              onClick={() => remove(item)}
              aria-label={'Remove ' + item.name}
            >
              <Trash2 />
            </button>
          </div>
        );
      })}
    </section>
  );
}

function Question({ question: q, answer, busy }) {
  const [lookup, setLookup] = useState(q.kind === 'date' && q.lookup_status !== 'no_match');
  const [expiry, setExpiry] = useState('');
  const [choices, setChoices] = useState(
    q.suggested_extras.map((i) => ({ ...i, checked: false, expiry_date: '' }))
  );
  const picked = choices.filter((i) => i.checked);
  const change = (i, data) => setChoices(choices.map((x, n) => (n === i ? { ...x, ...data } : x)));
  const est = q.estimate;
  return (
    <section className="card question" aria-live="polite">
      <div className="row">
        <div className="kicker">
          <CircleAlert /> Confirmation needed
        </div>
        <button disabled={busy} className="text" onClick={() => answer('cancel')}>
          Cancel request
        </button>
      </div>
      <h2>{q.item?.name || 'A few extras'}</h2>
      {(q.kind !== 'date' || q.lookup_status) && <p>{q.message}</p>}
      {q.kind === 'extras' ? (
        <>
          {choices.map((item, i) => (
            <div key={i} className="extra">
              <label>
                <input
                  type="checkbox"
                  checked={item.checked}
                  onChange={(e) => change(i, { checked: e.target.checked })}
                />
                {item.name} · {amount(item)}
              </label>
              <label>
                Expiry date (optional)
                <input
                  disabled={!item.checked}
                  type="date"
                  value={item.expiry_date}
                  onChange={(e) => change(i, { expiry_date: e.target.value })}
                />
              </label>
            </div>
          ))}
          <button
            className="primary"
            disabled={!picked.length || busy}
            onClick={() =>
              answer('add', {
                items: picked.map(({ checked, expiry_date, ...item }) => ({
                  ...item,
                  expiry_date: expiry_date || null,
                })),
              })
            }
          >
            Add selected &amp; continue <ArrowRight />
          </button>
        </>
      ) : (
        <>
          {est && (
            <div className="estimate">
              <p>
                {est.guidance} Starting from {est.reference_date}.
              </p>
              <a href={est.source} target="_blank" rel="noreferrer">
                View source <ArrowUpRight />
              </a>
              <button className="primary" disabled={busy} onClick={() => answer('accept')}>
                Confirm estimate
              </button>
            </div>
          )}
          {lookup ? (
            <form
              className="inline"
              onSubmit={(e) => {
                e.preventDefault();
                answer('lookup', Object.fromEntries(new FormData(e.target)));
              }}
            >
              <label>
                Purchase date
                <input
                  required
                  type="date"
                  name="reference_date"
                  max={dayString()}
                  defaultValue={q.reference_date || dayString()}
                />
              </label>
              <button disabled={busy} className="primary">
                Estimate expiry
              </button>
            </form>
          ) : (
            <form
              className="inline"
              onSubmit={(e) => {
                e.preventDefault();
                answer('date', { expiry_date: expiry });
              }}
            >
              <label>
                Expiry date
                <input
                  required
                  type="date"
                  value={expiry}
                  onChange={(e) => setExpiry(e.target.value)}
                />
              </label>
              <button disabled={busy || !expiry} className="primary">
                Use this date
              </button>
            </form>
          )}
          <div className="inline">
            {!est && q.lookup_status !== 'no_match' && (
              <button className="text" disabled={busy} onClick={() => setLookup(!lookup)}>
                {lookup
                  ? 'Enter expiry date'
                  : q.lookup_status === 'unavailable'
                    ? 'Retry lookup'
                    : 'Use purchase date'}
              </button>
            )}
            <button className="text" disabled={busy} onClick={() => answer('skip')}>
              Skip this item
            </button>
          </div>
        </>
      )}
    </section>
  );
}

const kitchenFractions = {
  0.125: '⅛',
  0.25: '¼',
  0.333: '⅓',
  0.5: '½',
  0.667: '⅔',
  0.75: '¾',
  1.5: '1½',
};
function RecipeIngredients({ ingredients }) {
  const main = ingredients.filter((i) => !i.is_staple);
  const staples = ingredients.filter((i) => i.is_staple);
  return (
    <div className="recipe-ingredients">
      <h4>From your pantry</h4>
      <ul>
        {main.map((i, n) => (
          <li key={n}>
            <b>{amount(i)}</b> {i.name}
          </li>
        ))}
      </ul>
      {staples.length > 0 && (
        <>
          <h4>Kitchen basics</h4>
          <small>Assumed on hand</small>
          <ul>
            {staples.map((i, n) => (
              <li key={n}>
                <b>
                  {kitchenFractions[i.quantity] || i.quantity}{' '}
                  {i.unit === 'cup' && i.quantity > 1 ? 'cups' : i.unit}
                </b>{' '}
                {i.name}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function RecipeGroup({ recipes, latest = false }) {
  const headingId = latest ? 'latest-recipes' : 'previous-recipes';
  return (
    <section className={latest ? 'recipe-group latest' : 'recipe-group'} aria-labelledby={headingId}>
      <h2 id={headingId}>
        {latest ? <Sparkles /> : <BookOpen />}
        {latest ? 'Latest suggestions' : 'Previous recipes'}
        <span className="count">{recipes.length}</span>
      </h2>
      {recipes.map((recipe) => (
        <details className="card" key={recipe.id}>
          <summary>
            <div className="grow">
              <div className="recipe-meta">
                <span className="kicker">{recipe.label}</span>
                <time dateTime={recipe.created_at}>
                  <CalendarDays />
                  {recipeTimestamp.format(new Date(recipe.created_at))}
                </time>
              </div>
              <h3>{recipe.title}</h3>
              <p>{recipe.description}</p>
              <div className="times">
                <span>
                  <Users />
                  {recipe.servings} {recipe.servings === 1 ? 'serving' : 'servings'}
                </span>
                <span>
                  <Clock3 />
                  {recipe.preparation_time_minutes} min prep · {recipe.cooking_time_minutes} min cook
                </span>
              </div>
            </div>
            <ChevronDown className="chevron" />
          </summary>
          <div className="recipe">
            <RecipeIngredients ingredients={recipe.ingredients} />
            <div>
              <h4>Method</h4>
              <ol>
                {recipe.instructions.map((step, i) => (
                  <li key={i}>{step}</li>
                ))}
              </ol>
            </div>
          </div>
        </details>
      ))}
    </section>
  );
}

function History({ recipes }) {
  if (!recipes.length) {
    return (
      <section className="history card empty">
        <span className="empty-icon">
          <CookingPot />
        </span>
        <h2>No recipes yet</h2>
        <p>Recipes you generate from your pantry will appear here.</p>
      </section>
    );
  }

  // All alternatives from a single request share a generation ID, even after a refresh.
  const latestId = recipes[0].generation_id;
  const latest = recipes.filter((recipe) => recipe.generation_id === latestId);
  const previous = recipes.filter((recipe) => recipe.generation_id !== latestId);
  return (
    <div className="history">
      <RecipeGroup recipes={latest} latest />
      {previous.length > 0 && <RecipeGroup recipes={previous} />}
    </div>
  );
}

function App() {
  const [page, setPage] = useState('pantry');
  const [today, setToday] = useState(dayString());
  const [items, setItems] = useState([]);
  const [history, setHistory] = useState([]);
  const [edit, setEdit] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('Opening pantry');
  const [ready, setReady] = useState(false);
  const q = result?.pending;
  async function refresh() {
    const [stock, recipes] = await Promise.all([api('/pantry'), api('/recipes/history')]);
    setItems(stock);
    setHistory(recipes);
    setToday(dayString());
  }
  async function task(label, fn) {
    setError('');
    setBusy(label);
    try {
      await fn();
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally {
      setBusy('');
    }
  }
  async function open(newSession = false) {
    await task('Opening pantry', async () => {
      let key = localStorage.getItem(sessionKey);
      if (key) {
        try {
          await api('/sessions/current');
        } catch (e) {
          if (![404, 422].includes(e.status)) throw e;
          key = null;
        }
      }
      if (!key || newSession) {
        const s = await api('/sessions', 'POST', null, key);
        localStorage.setItem(sessionKey, s.session_id);
      }
      await refresh();
      setResult(await api('/recipes/pending'));
      setReady(true);
      setEdit(null);
      setPage('pantry');
    });
  }
  useEffect(() => {
    open();
    const timer = setInterval(() => setToday(dayString()), 60000);
    const changed = (e) => {
      if (e.key === sessionKey) location.reload();
    };
    window.addEventListener('storage', changed);
    return () => {
      clearInterval(timer);
      window.removeEventListener('storage', changed);
    };
  }, []);
  function changePantry(label, path, method, body) {
    return task(label, async () => {
      await api(path, method, body);
      setEdit(null);
      setResult(null);
      await refresh();
    });
  }
  function save(body) {
    return edit
      ? changePantry('Saving', `/pantry/${edit.id}`, 'PATCH', body)
      : changePantry('Saving', '/pantry', 'POST', body);
  }
  function confirmEstimate(item, estimate) {
    return changePantry('Saving', `/pantry/${item.id}/estimate`, 'POST', {
      purchase_date: estimate.reference_date,
      confirm: estimate,
    });
  }
  function remove(item) {
    if (!confirm('Remove ' + item.name + ' from your pantry?')) return;
    return changePantry('Removing', `/pantry/${item.id}`, 'DELETE');
  }
  async function generate(action, fields = {}) {
    await task('Finding recipes', async () => {
      let response;
      try {
        response = action
          ? await api('/recipes/confirm', 'POST', { request_id: q.request_id, action, ...fields })
          : await api('/recipes/generate', 'POST');
      } catch (e) {
        setResult(await api('/recipes/pending').catch(() => null));
        throw e;
      } finally {
        await refresh();
      }
      // Switch only after the new cards arrive so the previous batch never flashes as latest.
      setResult(response);
      setEdit(null);
      setPage(response.status === 'ready' ? 'history' : 'pantry');
      if (response.status === 'ready') window.scrollTo(0, 0);
    });
  }
  const inPantry = page === 'pantry';
  const pantryDisabled = Boolean(busy || q || !ready);
  const due = items.filter((item) => isDueSoon(daysLeft(item, today))).length;
  return (
    <>
      <header>
        <div className="shell row head">
          <a
            className="brand"
            href="/"
            onClick={(e) => {
              e.preventDefault();
              setPage('pantry');
            }}
          >
            <span>
              <Sprout />
            </span>
            Just In Thyme
          </a>
          <nav>
            {[
              ['pantry', 'My pantry', ShoppingBasket],
              ['history', 'Recipe history', BookOpen],
            ].map(([k, name, Icon]) => (
              <button
                key={k}
                aria-current={page === k ? 'page' : undefined}
                onClick={() => setPage(k)}
              >
                <Icon />
                {name}
              </button>
            ))}
          </nav>
          <button
            className="text new"
            title="Start a fresh session with the same pantry"
            disabled={pantryDisabled}
            onClick={() => open(true)}
          >
            <RotateCw />
            New session
          </button>
        </div>
      </header>
      <main className="shell">
        <section className="hero">
          <div className="kicker">
            <CalendarDays />
            {new Date(today + 'T12:00:00').toLocaleDateString('en-US', {
              weekday: 'long',
              month: 'long',
              day: 'numeric',
            })}
          </div>
          <h1>
            {inPantry ? (
              <>
                My <em>pantry</em>
              </>
            ) : (
              <>
                Recipe <em>history</em>
              </>
            )}
          </h1>
          <p>
            {inPantry
              ? due
                ? due + ' ' + (due === 1 ? 'item is' : 'items are') + ' due within three days.'
                : 'Turn ingredients you have into meals before they expire.'
              : 'Each pantry keeps its 10 most recent recipes.'}
          </p>
          {inPantry ? (
            <button
              className="primary"
              disabled={pantryDisabled || !items.length}
              onClick={() => generate()}
            >
              {busy === 'Finding recipes' ? (
                <>
                  <LoaderCircle className="spin" />
                  Finding recipes…
                </>
              ) : (
                <>
                  <Sparkles />
                  Find recipes
                </>
              )}
            </button>
          ) : (
            <button className="primary" onClick={() => setPage('pantry')}>
              <ShoppingBasket />
              Back to pantry
            </button>
          )}
          <img src="/assets/harvest.svg" alt="" />
        </section>
        {error && (
          <div role="alert" className="notice error">
            <CircleAlert />
            {error}
            <button className="text" onClick={() => open()}>
              Refresh
            </button>
          </div>
        )}
        {result && (result.explanation || result.notices.length > 0) && (
          <section className="notice" role="status">
            <Leaf />
            <div>
              {result.explanation && <p>{result.explanation}</p>}
              {result.notices.map((n, i) => (
                <p key={i}>{n}</p>
              ))}
            </div>
            <button
              aria-label="Dismiss"
              className="icon"
              onClick={() => setResult({ ...result, notices: [], explanation: null })}
            >
              <X />
            </button>
          </section>
        )}
        {q && <Question key={q.request_id} question={q} answer={generate} busy={!!busy} />}
        {inPantry ? (
          <div className="dashboard">
            <PantryForm save={save} edit={edit} reset={() => setEdit(null)} busy={pantryDisabled} />
            <Inventory
              items={items}
              today={today}
              confirmEstimate={confirmEstimate}
              pending={!!q}
              busy={pantryDisabled}
              edit={setEdit}
              remove={remove}
            />
          </div>
        ) : (
          <History recipes={history} />
        )}
        <footer>
          <ChefHat />
          Recipes are AI-generated. Estimated dates are for planning only. Check labels and storage
          before cooking.
        </footer>
      </main>
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);
