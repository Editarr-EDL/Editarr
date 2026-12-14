import { Fragment } from "react";
import { navigate } from "../routes";

export type Breadcrumb = { label: string; route?: string };

/** Render the catalog breadcrumb trail; linked crumbs navigate through `onNavigate`. */
export function LibraryBreadcrumbs({
  crumbs,
  onNavigate = navigate,
}: {
  crumbs: Breadcrumb[];
  onNavigate?: (route: string) => void;
}) {
  return <nav className="library-breadcrumbs" aria-label="Breadcrumb"><ol>{crumbs.map((crumb, index) => <Fragment key={`${crumb.label}-${index}`}>{index > 0 && <li className="breadcrumb-separator" aria-hidden="true">›</li>}<li>{crumb.route ? <button className="breadcrumb-link" onClick={() => onNavigate(crumb.route!)}>{crumb.label}</button> : <span aria-current="page">{crumb.label}</span>}</li></Fragment>)}</ol></nav>;
}
