---
id: 3001
state: approved
created: 2019-10-03
js_scripts:
  - /assets/js/graphviz/viz.js
  - /assets/js/graphviz/lite.render.js
  - /assets/js/aip/aip-graphviz.js
---

# Actions on Acme AIP Process

This AIP extends [AIP-1][] with details specific to Actions on Acme AIPs. Any
details of [AIP-1][] not modified or contradicted by this AIP also apply to
Actions on Acme AIPs.

## Stakeholders

As with any process there are many different stakeholders when it comes to
reviewing and working with AIPs. Below is a summary of the escalation path
starting with the API producer.

```graphviz
digraph d_front_back {
  rankdir=BT;
  ranksep=0.3;
  node [ style="filled,solid" shape=box fontname="Roboto" ];

  producer [ label="API Producer" ];
  editors [ label="AIP Editors" ];
  aog_editors [ label="Actions on Acme AIP Editors" ];
  tl_infra [ label="Infrastructure TL" ];
  tl_design [ label="Design TL" ];
  tl [ label="TL" ];

  producer -> aog_editors;
  aog_editors -> editors;
  editors -> tl_infra -> tl;
  editors -> tl_design -> tl;
}
```

### Actions on Acme Editors

The Actions on Acme editors are the set of people who make decisions on
Actions on Acme AIPs before escalation to the general editors defined in
[AIP-1][].

The list of Actions on Acme AIP editors is currently:

- Ali Ibrahim ([@ahahibrahim][])
- Richard Frankel ([@rofrankel][])
- Shuyang Chen ([@Canain][])

The Actions on Acme editors have the same responsibilities as the general
editors. They also have the additional responsibility of establishing
correctness of, and leadership support for, the contents of Actions on Acme
AIPs.

Actions on Acme AIP editorship is by invitation of the current Actions on
Acme editors.

[aip-1]: ../0001.md
[@ahahibrahim]: https://github.com/ahahibrahim
[@rofrankel]: https://github.com/rofrankel
[@canain]: https://github.com/Canain
