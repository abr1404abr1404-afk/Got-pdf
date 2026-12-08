/**
 * Alfalqi PDF editor engine boundary.
 * Product UI imports only this module. The implementation is replaceable;
 * UI code must not depend on upstream application paths or backend sessions.
 * Current implementation: isolated, pinned PDFium/EditCore evaluation engine.
 * See THIRD_PARTY_NOTICES.md for provenance and license notices.
 */
export {
  openFile, engineReady, setOnSaved, saveFile, endEdit, setZoom, getZoom,
  getDocDescription,
} from "./vendor/bentopdf-editcore/editcore/app.js";
