"use client";

import {Check, ChevronDown} from "lucide-react";
import {useEffect, useRef, useState} from "react";

type Option = {value: string; label: string};

export function PurpleSelect({value, defaultValue = "", options, onChange, ariaLabel, name, required = false, disabled = false}:{
  value?: string;
  defaultValue?: string;
  options: Option[];
  onChange?: (value: string) => void;
  ariaLabel: string;
  name?: string;
  required?: boolean;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [internalValue, setInternalValue] = useState(defaultValue);
  const root = useRef<HTMLDivElement>(null);
  const currentValue = value ?? internalValue;
  const selected = options.find(option => option.value === currentValue) ?? options[0];

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    const form = root.current?.closest("form");
    const reset = () => {if (value === undefined) setInternalValue(defaultValue)};
    form?.addEventListener("reset", reset);
    return () => {document.removeEventListener("mousedown", close);form?.removeEventListener("reset", reset)};
  }, [defaultValue, value]);

  useEffect(() => {
    const card = root.current?.closest(".card") as HTMLElement | null;
    if (!open || !card) return;
    const previousPosition = card.style.position;
    const previousZIndex = card.style.zIndex;
    const previousOverflow = card.style.overflow;
    card.style.position = "relative";
    card.style.zIndex = "100";
    card.style.overflow = "visible";
    return () => {
      card.style.position = previousPosition;
      card.style.zIndex = previousZIndex;
      card.style.overflow = previousOverflow;
    };
  }, [open]);

  return <div className={`relative ${open ? "z-[100]" : "z-0"}`} ref={root}>
    {name && <select className="sr-only" name={name} value={currentValue} required={required} onChange={() => undefined} tabIndex={-1} aria-hidden="true">{options.map(option => <option value={option.value} key={option.value}>{option.label}</option>)}</select>}
    <button
      type="button"
      className="flex w-full items-center justify-between border border-violet-400/25 bg-[#100a1d]/80 px-4 py-3 text-left font-normal text-violet-50 outline-none hover:border-violet-300 focus:border-violet-300 focus:ring-4 focus:ring-violet-400/10"
      aria-label={ariaLabel}
      aria-haspopup="listbox"
      aria-expanded={open}
      disabled={disabled}
      onClick={() => setOpen(current => !current)}
      onKeyDown={event => {if (event.key === "Escape") setOpen(false)}}
    >
      {selected.label}<ChevronDown className={`transition-transform ${open ? "rotate-180" : ""}`} size={17}/>
    </button>
    {open && <div className="absolute z-[110] mt-1 max-h-80 w-full overflow-y-auto rounded-xl border border-violet-300/30 bg-[#211238] p-1 shadow-2xl shadow-black/50" role="listbox">
      {options.map(option => {
        const active = option.value === currentValue;
        return <button
          type="button"
          role="option"
          aria-selected={active}
          className={`flex w-full items-center justify-between rounded-lg px-4 py-2.5 text-left font-normal text-white ${active ? "bg-violet-600" : "bg-[#211238] hover:bg-violet-500"}`}
          key={option.value}
          onClick={() => {if (value === undefined) setInternalValue(option.value);onChange?.(option.value);setOpen(false)}}
        >
          {option.label}{active && <Check size={16}/>} 
        </button>;
      })}
    </div>}
  </div>;
}
