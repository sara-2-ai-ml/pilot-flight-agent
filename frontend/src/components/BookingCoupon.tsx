import { useMemo, useRef, useState, type FormEvent } from "react";
import { AlertCircle, Calendar, PlaneLanding, PlaneTakeoff, Search, User } from "lucide-react";
import type { BookingForm } from "../types";
import { AIRPORTS, airportCode } from "../lib/airports";

type BookingCouponProps = {
  form: BookingForm;
  loading: boolean;
  onChange: (field: keyof BookingForm, value: string) => void;
  onSubmit: () => void;
};

type FieldErrors = Partial<Record<keyof BookingForm, string>>;

const FIELDS: Array<{
  key: keyof BookingForm;
  label: string;
  placeholder: string;
  icon: typeof PlaneTakeoff;
  type?: string;
}> = [
  { key: "departure", label: "From", placeholder: "City or airport", icon: PlaneTakeoff },
  { key: "arrival", label: "To", placeholder: "City or airport", icon: PlaneLanding },
  { key: "departureDate", label: "Departure Date", placeholder: "Select date", icon: Calendar, type: "date" },
  { key: "returnDate", label: "Return Date", placeholder: "Optional", icon: Calendar, type: "date" },
  { key: "passengers", label: "Travelers", placeholder: "1", icon: User, type: "number" },
];

/** Airlines open schedules roughly 11 months ahead. */
const MAX_DAYS_AHEAD = 330;
const MAX_TRAVELERS = 9;

function toIsoLocal(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function validateBookingForm(form: BookingForm, today: string, maxDate: string): FieldErrors {
  const errors: FieldErrors = {};
  const origin = airportCode(form.departure);
  const destination = airportCode(form.arrival);

  if (!form.departure.trim()) errors.departure = "Where are you flying from?";
  else if (!origin) errors.departure = "Pick an airport from the list or type a 3-letter code (e.g. TIA).";

  if (!form.arrival.trim()) errors.arrival = "Where are you flying to?";
  else if (!destination) errors.arrival = "Pick an airport from the list or type a 3-letter code (e.g. FRA).";
  else if (origin && origin === destination) errors.arrival = "Destination must be different from departure.";

  if (!form.departureDate) errors.departureDate = "Choose a departure date.";
  else if (form.departureDate < today) errors.departureDate = "That date has already passed.";
  else if (form.departureDate > maxDate) errors.departureDate = "Flights can be searched up to 11 months ahead.";

  if (form.returnDate) {
    if (form.departureDate && form.returnDate < form.departureDate) {
      errors.returnDate = "Return can't be before departure.";
    } else if (form.returnDate < today) {
      errors.returnDate = "That date has already passed.";
    } else if (form.returnDate > maxDate) {
      errors.returnDate = "Flights can be searched up to 11 months ahead.";
    }
  }

  const travelers = Number(form.passengers);
  if (!form.passengers.trim() || !Number.isInteger(travelers) || travelers < 1 || travelers > MAX_TRAVELERS) {
    errors.passengers = `1–${MAX_TRAVELERS} travelers per booking.`;
  }

  return errors;
}

export function BookingCoupon({ form, loading, onChange, onSubmit }: BookingCouponProps) {
  const [submitted, setSubmitted] = useState(false);
  const [touched, setTouched] = useState<Partial<Record<keyof BookingForm, boolean>>>({});
  const formRef = useRef<HTMLFormElement>(null);

  const { today, maxDate } = useMemo(() => {
    const now = new Date();
    const max = new Date(now);
    max.setDate(max.getDate() + MAX_DAYS_AHEAD);
    return { today: toIsoLocal(now), maxDate: toIsoLocal(max) };
  }, []);

  const errors = validateBookingForm(form, today, maxDate);
  const visibleError = (key: keyof BookingForm) => (submitted || touched[key] ? errors[key] : undefined);
  const hasVisibleErrors = FIELDS.some(({ key }) => visibleError(key));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitted(true);
    const firstInvalid = FIELDS.find(({ key }) => errors[key]);
    if (firstInvalid) {
      formRef.current?.querySelector<HTMLInputElement>(`[name="${firstInvalid.key}"]`)?.focus();
      return;
    }
    onSubmit();
  };

  const inputLimits = (key: keyof BookingForm) => {
    if (key === "departureDate") return { min: today, max: maxDate };
    if (key === "returnDate") return { min: form.departureDate || today, max: maxDate };
    if (key === "passengers") return { min: 1, max: MAX_TRAVELERS, step: 1, inputMode: "numeric" as const };
    return {};
  };

  return (
    <section id="search" className="booking-coupon" aria-label="Flight search">
      <div className="coupon-heading">
        <div>
          <span className="coupon-kicker">Prefer a form?</span>
          <h2>Search flights directly</h2>
        </div>
        <p>PILOT uses the same trip details whether you type or chat.</p>
      </div>
      <form
        ref={formRef}
        className={`coupon-grid ${hasVisibleErrors ? "coupon-grid--errors" : ""}`}
        onSubmit={handleSubmit}
        noValidate
      >
        {FIELDS.map(({ key, label, placeholder, icon: Icon, type = "text" }) => {
          const error = visibleError(key);
          const errorId = `coupon-error-${key}`;
          return (
            <label key={key} className="coupon-field">
              <span className="coupon-label"><Icon size={14} strokeWidth={2} />{label}</span>
              <input
                name={key}
                type={type}
                {...inputLimits(key)}
                value={form[key]}
                onChange={(event) => onChange(key, event.target.value)}
                onBlur={() => setTouched((prev) => ({ ...prev, [key]: true }))}
                placeholder={placeholder}
                list={key === "departure" || key === "arrival" ? "airport-options" : undefined}
                autoComplete="off"
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                disabled={loading}
              />
              {error && (
                <span id={errorId} className="coupon-error" role="alert">
                  <AlertCircle size={12} aria-hidden="true" />
                  {error}
                </span>
              )}
            </label>
          );
        })}
        <datalist id="airport-options">
          {AIRPORTS.map((airport) => <option key={airport} value={airport} />)}
        </datalist>
        <button type="submit" className="coupon-submit" disabled={loading}>
          <Search size={17} />{loading ? "Searching…" : "Search Flights"}
        </button>
      </form>
    </section>
  );
}
