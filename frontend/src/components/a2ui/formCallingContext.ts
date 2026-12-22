"use client";

import { createContext } from "react";

/**
 * Whether a tool is still checking a value or listing options for the enclosing A2UI
 * form. The renderer counts a check in progress as passed, so buttons wait for this.
 */
export const FormCallingContext = createContext(false);
