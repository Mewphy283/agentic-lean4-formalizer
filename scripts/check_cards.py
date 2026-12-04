"""Validate blueprint card structure and internal links."""
import argparse
import re
if __package__:
    from ._common import (add_config_args, load_config, card_files, read_text, parse_card, parse_frontmatter,
                         markdown_links, local_link, extract_lean_links, COVERAGE, utf8_stdout)
else:
    from _common import (add_config_args, load_config, card_files, read_text, parse_card, parse_frontmatter,
                         markdown_links, local_link, extract_lean_links, COVERAGE, utf8_stdout)

def check(cfg):
    errors=[]
    seen={}
    for path in card_files(cfg.cards_dir):
        label=str(path.relative_to(cfg.root_dir)) if path.is_relative_to(cfg.root_dir) else path.name
        def err(msg):
            errors.append(f"{label}: {msg}")
        stem=path.stem.casefold()
        if stem in seen:
            err(f"duplicate card ID: {seen[stem]}")
        seen[stem]=label
        txt=read_text(path)
        try:
            front=parse_frontmatter(txt)
            if not isinstance(front.get("kind"),str) or not front["kind"]:
                err("missing kind")
        except ValueError as exc:
            err(str(exc))
        c=parse_card(path,cfg)
        if path.is_relative_to(cfg.math_dir):
            if c["kind"] in {"theorem","proposition","lemma","corollary","assumption"}:
                required=["assumptions","statement"]
                if c["kind"]=="assumption":
                    if c["status"]!="assumed":
                        err("assumption requires status: assumed")
                else:
                    required.append("proof")
                for key in required:
                    if not c[key]:
                        err(f"missing {key.title()} section")
            if re.search(r"^##[ \t]+Lean[ \t]*$",txt,re.M):
                if c["coverage"] not in COVERAGE:
                    err("invalid Lean coverage")
                if not c["decls"]:
                    err("missing valid Lean declaration link")
                for name,raw in markdown_links(c["lean"]):
                    dest=local_link(raw,path.parent)
                    if dest and dest.suffix==".lean" and not extract_lean_links(f"[{name}]({raw})",path,cfg):
                        err("invalid Lean declaration link")
        for _,raw in markdown_links(txt):
            dest=local_link(raw,path.parent)
            if dest and (not dest.is_relative_to(cfg.root_dir) or not dest.is_file()):
                err(f"invalid internal link: {raw}")
    return errors

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    a=p.parse_args()
    cfg=load_config(a.config,a.root)
    if not cfg.cards_dir.is_dir():
        p.error("cards directory does not exist")
    errors=check(cfg)
    for e in errors:
        print(e)
    print(f"{len(errors)} error(s)")
    return bool(errors)

if __name__=="__main__":
    raise SystemExit(main())
