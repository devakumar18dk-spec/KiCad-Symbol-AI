# Symbol Specification

## Internal Symbol Schema

{
"component": "STM32F103C8T6",
"reference": "U",
"description": "32-bit MCU",
"pins": [
{
"number": "1",
"name": "VBAT",
"type": "power_input",
"side": "left",
"orientation": "horizontal"
}
]
}

## Allowed Pin Types

* input
* output
* bidirectional
* passive
* power_input
* power_output
* open_collector
* tri_state
* no_connect

## Allowed Sides

* left
* right
* top
* bottom

## Layout Rules

* Power pins prefer top
* Ground pins prefer bottom
* GPIO pins prefer left
* Communication pins prefer right
* Preserve datasheet grouping when possible

## Export Target

* KiCad version 9 `.kicad_sym`
* Must open without warnings in KiCad
