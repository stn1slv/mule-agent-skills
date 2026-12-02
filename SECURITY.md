# Security

## Reporting a problem

Please do not report security problems in public issues. Use GitHub's private vulnerability reporting instead: open the **Security** tab of this repository and choose **Report a vulnerability**.

Include what you found, how to reproduce it and which version you used.

## Scope

The skills run Python scripts and Maven on your machine, on the Mule project you point them at. Problems in these scripts are in scope, for example a script that reads or writes outside the project, starts a network call the documentation does not mention, or prints a secret value. Problems in Mule, MUnit, Maven or the agent that loads the skills belong to those projects.

Only the latest release is supported.
