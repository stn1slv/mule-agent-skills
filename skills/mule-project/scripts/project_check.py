"""Check the property files, secure properties and mule-artifact.json of a Mule 4 project, per environment.

Usage:
    python3 project_check.py [--project DIR]
                             [--start ENV ...] [--property KEY=VALUE ...] [--maven PATH] [--offline] [--timeout SECONDS]

Without --start the check is static and fast. It finds the property files that
<configuration-properties> and <secure-properties:config> load with a
${mule.env} placeholder (or the one property that the file names use, such as
${env}: "environment_property"), so every environment's file is read, not only
the one the tests use. A file chosen by any other property is not checked
(env-unknown, a warning). A file loaded without a placeholder, such as common.yaml, holds
keys for every environment and is never an environment itself. Nor is a file that the
pattern matches but whose environment name is common, shared, global, default,
defaults, base or application: such a name marks a shared file, unless a
global-property sets the environment property to it. Nor is an API specification or a
Kubernetes manifest; a file that has no key in common with the others, when those have,
such as messages.yaml beside dev.yaml and prod.yaml, unless a word such as test or prod
in its name says that it is an environment; or a file with a dot in its name, such as
dev.local.yaml, that holds less than half of the keys of the others, unless its name
says that it is an environment, such as prod.eu.yaml. It reports:

- yaml-type (error): a value that YAML 1.1 reads as a number, a boolean, a null
  or a date, such as 443, 1e5, 12:30, true, yes, ~ or an empty value. Mule then does not start
  in that environment: "YAML configuration properties only supports string
  values". Quote it: "443". The same for an item of a list, inline or block, also
  one that is a map or a list, and for a value in an inline map {port: 443}:
  "List of complex objects are not supported as property values" (measured on
  Mule 4.9.22). Also a key that YAML does not read as text, such as 404: or no:,
  "class java.lang.Integer cannot be cast to class java.lang.String" (measured on
  Mule 4.9.22). Quote it: "404":.
- yaml-tab, yaml-syntax (error): a file that Mule cannot read, such as a quoted
  value that is not closed, an unknown escape in double quotes ("\\d"), a value
  without quotes that starts with @, %, * or ! or holds a colon and a space, or a line
  whose indentation fits no key. Block scalars (| and >), values that continue on
  the next line, inline maps and lists are accepted; anchors and aliases are not
  followed, so env-parity skips such files. The reader was compared with the
  property reader of Mule 4.9.22 and its SnakeYAML 2.3 on 415 small files.
- property-bom (error): a property file that starts with a byte order mark. Mule
  4.9.22 did not find its first key, nor the keys under it, in a YAML and in a
  .properties file (measured).
- yaml-duplicate (error): a key written twice under the same parent. The later
  one wins; a later block replaces the whole earlier block, so its other keys
  are gone.
- env-parity (warning): a key that the configuration reads, set for one
  environment and missing for another, or an environment without a file. The
  platform may set such a key; ports in the MUnit plugin's dynamicPorts and
  keys of a file loaded for every environment are not reported, nor keys
  read only as p('key') default ..., where the default applies. A property that is
  read by a value, such as url: "https://${host}", counts where that value stands. An
  environment file that lacks at least 5 of the keys read from its source,
  and at least half of them, gets one finding that lists them.
- secure-prefix (error): ${key} or p('key') for a key that only a secure
  properties file holds. ${key} stops the start; p('key') returns null without
  an error. Write ${secure::key} or p('secure::key'). Also for a key whose value is
  ![...] in a file that configuration-properties loads: the read gives that text.
- secure-missing (error): secure::key that no secure properties file holds.
- secure-plain (warning): a value in a secure properties file that is not
  encrypted (not ![...]).
- plain-secret (warning): a key named like a secret (password, pass, passphrase,
  credentials, secret, token, apikey, client secret, secret key, private or
  access key) with a literal value
  that looks generated (16 or more characters with lower case letters, upper
  case letters and digits, or 32 hexadecimal digits, also as a UUID; not a URL, a
  path with a query string, the name of a key file, a topic, a queue or an endpoint,
  or a sentence), or any key with a private key or with a password in a JDBC URL, in a
  plain property file under src/main/resources: the secret is stored in the
  application. Files in src/test/resources are not
  checked. A global-property with such a name and value is reported too, also
  when the deployment sets another value. A name whose last segment is only
  "key" counts when the two last segments name a secret, such as encrypt.key
  or mule.key. The message never shows the value.
- file-name (error): the name of a configuration-properties file with which Mule 4.9.22
  did not start (measured): it ends in neither .yaml nor .properties ("must end with
  yaml or properties extension"; .yml too), it starts with classpath:, which Mule takes
  as part of the name, or it has a backslash before ${, which makes the ${...} plain
  text.
- properties-syntax (error): a .properties file with \\u and no four hexadecimal digits
  after it, such as a Windows path C:\\users: Mule does not start ("Malformed \\uxxxx
  encoding", measured on 4.9.22).
- property-files (warning): a property file that no file in src/main/resources,
  src/test/resources or a dependency jar in the local Maven repository matches. Also:
  the configuration reads properties, but no file in
  src/main/mule loads a property file, so none was checked; they can come
  from an imported file, such as one from a library, or from the deployment.
  Without this warning the result would be clean although nothing was read.
- config-unread (warning): a configuration file that cannot be read as XML, for example
  in an encoding that Python does not know, such as GB2312: nothing in it was checked.
- conventions-invalid (warning): the team's mule-conventions.yaml cannot be read or
  has a wrong setting, so none of its settings was used.
- conventions-ignored (warning): a part of the team's conventions has no effect: a file
  mule-conventions.yml (the name must end in .yaml), a rule id that no rule has, or a
  guide that is missing.
- deployment-target (warning): the team's mule-conventions.yaml sets
  deployment.target, and a deployment section of the mule-maven-plugin in a POM
  of the project deploys to another target.
- deploy-plain-secret (warning): a key named like a secret in the plain
  <properties> of a cloudhub2Deployment or runtimeFabricDeployment section of
  pom.xml or of another POM file of the project, such as a deployment POM of a
  CI pipeline: the platform stores it without encryption, while
  <secureProperties> are encrypted (MuleSoft documentation). Also for a
  ${...} value, which CI fills in at deployment.
- secure-file (warning): a secure-properties:config with fileLevelEncryption, the
  attribute for a file that is encrypted as a whole (MuleSoft documentation;
  not measured). Its content is not YAML, so its keys are not checked; that
  each environment has the file still is.
- secure-placeholder (warning): ![...] with characters that Mule's Base64
  decoder rejects, such as ![REPLACE_WITH_KEY]: a value still to supply, not
  an encrypted one. Only the text before the first = is read, as the decoder
  does, and a value with a backslash escape or a non-ASCII character is
  skipped. The message never
  shows the value.
- secure-key (error): the encryption key written in the configuration instead
  of read from a property such as ${mule.key}, or that property set by a
  global-property or a plain property file of the project.
- akv-config-name (error): an Azure Key Vault properties provider configuration
  named "secret" or "certificate", or with "::" in its name. The provider
  stops the start (measured with provider 2.2.4 for "secret" and "::"; its code
  rejects "certificate" too).
- akv-legacy (error): a read in the legacy form
  ${azure-key-vault-properties-provider::secret::name} while the application
  has more than one provider configuration. The provider rejects it; write
  azure-key-vault-properties-provider::<config-name>::secret::name.
- akv-config-unknown (error): a read that names a provider configuration that
  the application does not define. Not reported when a configuration file is
  imported from outside the project (a library), which may define it.
- akv-certificate (error; a warning when pom.xml names a provider newer than
  2.2.4): a read of a certificate. Provider 2.2.4 gives an empty text for it,
  without an error (measured).
- akv-config-missing (warning): a provider read without any provider
  configuration in the project's files.
- akv-credentials (error): clientSecret written in the configuration, or read
  from a property that a global-property or a plain property file of the project
  sets. Empty values and ${...} values in those files are not reported.
- akv-attribute-property (warning): a provider attribute such as keyVaultName
  read from a property that only a property file defines. The provider cannot
  read property files (measured: "Couldn't find configuration property value");
  a system property or a global-property works.
- hcv-config-count (error): more than one HashiCorp Vault properties provider
  configuration. Every ${hashicorp::...} read goes to the first one that Mule
  loads (measured with provider 1.0.0); the documentation allows one.
- hcv-key (error): a ${hashicorp::...} read that is not path#field as the
  provider parses it (one '#', a path without leading, trailing or empty
  segments, '.' or '..'; '~0' or '~1' in a JSON Pointer field).
- hcv-credentials (error): the token, AppRole secretId or LDAP password written
  in the configuration, or set by a global-property or a plain property file.
- hcv-self-read (error): a provider setting that reads ${hashicorp::...}.
- hcv-config-missing (warning): HashiCorp Vault reads without a configuration.
- hcv-attribute-property (warning): a provider setting read from a property that
  only a property file defines (measured: the start fails).
- asm-config-count (error): more than one AWS Secrets Manager properties
  provider configuration. Every ${aws-secrets::...} read goes to the first one
  that Mule loads (measured with provider 1.2.2).
- asm-key (error): an ${aws-secrets::...} read without a secret name.
- asm-key-extra (warning): '::' after the secret name, which the provider
  ignores (measured), such as aws-secrets::secret::name.
- asm-credentials (error): accessKey or secretKey written in the configuration,
  or set by a global-property or a plain property file.
- asm-self-read (error): a provider setting that reads ${aws-secrets::...}.
- asm-config-missing (warning): AWS Secrets Manager reads without a configuration.
- asm-attribute-property (warning): a provider setting read from a property that
  only a property file defines (measured: the start fails).
- secrets-provider (warning): the team's mule-conventions.yaml names a source
  of secrets (configuration.secrets-provider) that the project does not
  configure, while it configures another one. Not reported for the default
  value, for "other", or when a configuration file is imported from outside
  the project.
- memory-database (warning): a Database connection uses a database in the memory of
  the runtime (H2, Derby or HSQLDB) in an environment whose name is not one of
  development or tests, such as prod: its data is gone after a restart.
- plain-http-port (warning): an http:request-connection without protocol, which is
  HTTP by default, has port 443 in an environment.
- database-login (warning): a Database connection to a server in such an environment
  has no user, no password, no connection properties and no login in its URL.
- driver-library (error): a Database connection loads a JDBC driver class that no
  <sharedLibrary> of the mule-maven-plugin holds, nor a dependency of one. A
  driverClassName="${...}" is read for each environment from its property files. The
  application starts, and the first database operation fails (measured on Mule
  4.9.22). Not reported when a listed library or a parent POM is not in the
  local Maven repository, with a domain, or with additionalPluginDependencies.
- artifact (error or warning): mule-artifact.json that is not valid JSON, a
  "configs" list that names a missing file or leaves out a configuration file,
  a minMuleVersion higher than the runtimeVersion of the MUnit plugin in pom.xml
  (the application does not start), and, from minMuleVersion 4.9 on, a missing
  javaSpecificationVersions or one with a Java version that the runtime does
  not support or that is older than 17 (warning: mule-maven-plugin 4.10.3 and
  later fails the build).
- deployment-java (warning): a cloudhub2Deployment section in pom.xml that
  deploys Mule 4.9 or later without <javaVersion>, whose documented default is
  Java 8 (from the MuleSoft documentation, not measured). Not reported when a
  parent POM names it or is not local, or when muleVersion names the Java
  version.
- old-runtime (warning): the runtimeVersion of the MUnit plugin (also as the
  property munit.runtimeVersion or runtimeVersion of the POM) or the
  muleVersion of a deployment section is older than Mule 4.9, in pom.xml or a
  parent POM. A low minMuleVersion alone is not reported: such an application
  runs on Mule 4.9 too (measured with 4.4.0 and 4.5.0 on 4.9.9).

--start ENV (repeatable) also starts the application once per environment, in
a throwaway copy under target/ that is deleted afterwards. The copy has no
tests of the project, only an empty generated one, and starts every flow
without starting flow sources: listeners and schedulers do not run. The
environment goes into environment_property. Global
configurations are created, and some connectors may open connections then
(database pools, brokers, token providers; not measured). The environment and each
--property are written into the copy's MUnit configuration, so they win over
the pom and global-property elements, and over a -D option in the plugin's
<argLines> (measured with MUnit 3.7.5 for the environment property).
The copy has no coverage limit and no pinned suite. When only a parent POM
declares the munit-maven-plugin, the copy declares it too, and its parent
reference points at the project's parent file (measured with Maven offline:
the plugin then came from the parent's pluginManagement). A start resolves the
${...} placeholders, not p() calls in expressions, which run only in a flow. Values of --property are
masked in the output. Use --start only for environments whose settings may be
used from this machine.

Output: {"check", "status", "environment_property", "environments", "files",
"findings", "starts"}.
status: "clean" (no error; warnings may remain), "errors", or "environment"
(Maven could not start the application in an environment).
Exit codes: 0 clean, 1 errors, 2 usage error, 3 environment problem.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import contextlib
import html
import json
import re
import secrets
import shutil
import xml.etree.ElementTree as ET
import xml.parsers.expat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import conventions
from mule_validate import TIMEOUT_SECONDS, MavenEnvironmentError, add_timeout, select_maven
from munit_run import RESERVED_PROPERTIES, _masked, _property, run_tests
from project_files import (
    BUILT_IN_PROPERTIES,
    XML_ERRORS,
    build_writes,
    copy_maven_folder,
    dependency_jars,
    keep_parent,
    local_file,
    local_repository,
    missing_parent,
    pom_walk,
    read_property_keys,
    runtime_versions,
    version_numbers,
)

CHECK = "project-check"
CORE = "{http://www.mulesoft.org/schema/mule/core}"
SECURE = "{http://www.mulesoft.org/schema/mule/secure-properties}"
AKV = "{http://www.mulesoft.org/schema/mule/azure-key-vault-properties-provider}"
AKV_PREFIX = "azure-key-vault-properties-provider"
# The Java versions of each Mule LTS version. Add the next LTS version here when it is released. A newer version that
# is not listed may name any Java from 17 on.
OLDEST_JAVA = 17
OLDEST_MULE = (4, 9)
RUNTIME_PLACES = {
    "muleVersion": "muleVersion of the deployment",
    "runtimeVersion": "runtimeVersion of the MUnit plugin, or its property munit.runtimeVersion",
}
LTS_JAVA = {(4, 9): ("17",)}
AKV_ARTIFACT = "mule4-azure-key-vault-properties-provider"
AKV_CERTIFICATE_EMPTY = (2, 2, 4)  # the last version measured to give an empty text for a certificate
AKV_ASSETS = ("secret", "certificate")  # the asset types of provider 2.2.4
HCV = "{http://www.mulesoft.org/schema/mule/hashicorp-vault-properties}"
HCV_PREFIX = "hashicorp"
HCV_AUTHENTICATION = {HCV + name for name in ("token-authentication", "approle-authentication", "ldap-authentication")}
HCV_CONFIG_ATTRIBUTES = ("address", "mount", "namespace")
HCV_SECRETS = ("token", "secretId", "ldapPassword")
ASM = "{http://www.mulesoft.org/schema/mule/aws-secrets-manager-properties-override}"
ASM_PREFIX = "aws-secrets"
# The settings of each connection element; only the access keys are secrets (an external ID is not, AWS says).
ASM_ATTRIBUTES = {
    ASM + "basic-connection": ("region", "accessKey", "secretKey", "endpoint"),
    ASM + "role-connection": ("roleARN", "externalId", "stsEndpoint"),
}
ASM_SECRETS = ("accessKey", "secretKey")
# The configuration element of each secret source that conventions.py names.
SECRET_SOURCES = {
    "secure-configuration-properties": SECURE + "config",
    "azure-key-vault": AKV + "config",
    "hashicorp-vault": HCV + "config",
    "aws-secrets-manager": ASM + "config",
}
POM = "{http://maven.apache.org/POM/4.0.0}"
DB = "{http://www.mulesoft.org/schema/mule/db}"
HTTP = "{http://www.mulesoft.org/schema/mule/http}"
MEMORY_URL = re.compile(r"jdbc:(?:h2:mem|derby:memory|hsqldb:mem):", re.IGNORECASE)
# The URL of a database server on another machine, up to the host. No "@" before it, except the one of Oracle: a login.
SERVER_URL = re.compile(
    r"jdbc:(?:(?:postgresql|mysql|mariadb|sqlserver)://|oracle:thin:@(?://)?)(?!localhost|127\.|\[?::1)\w[^@]*$",
    re.IGNORECASE,
)
# Words in a URL that can stand for a login: a user, a certificate, a wallet or the identity of the machine.
LOGIN_WORD = re.compile(
    r"user|passw|pwd|uid|login|auth|security|integrated|cert|ssl|wallet|tns|krb|kerberos|gss|jaas|iam|token|secret"
    r"|factory|service=|credential|trust",
    re.IGNORECASE,
)
# The start of the URL that a typed connection builds from its host.
TYPED_URLS = {
    DB + "my-sql-connection": "jdbc:mysql://",
    DB + "mssql-connection": "jdbc:sqlserver://",
    DB + "oracle-connection": "jdbc:oracle:thin:@",
}
# The driver classes that a typed connection of the Database connector tries to load (read from connector 1.14.17).
DRIVERS = {
    DB + "my-sql-connection": ("com.mysql.jdbc.Driver", "com.mysql.cj.jdbc.Driver"),
    DB + "mssql-connection": ("com.microsoft.sqlserver.jdbc.SQLServerDriver",),
    DB + "oracle-connection": ("oracle.jdbc.driver.OracleDriver",),
}
# Derby drivers whose class is in derbytools: the other jar that they need, and a class in it.
# Measured with 10.16.1.1 on Mule 4.9.22: with derbytools alone the class is found and no connection comes.
SPLIT_DRIVERS = {
    "org.apache.derby.jdbc.ClientDriver": ("derbyclient", "org/apache/derby/client/ClientAutoloadedDriver.class"),
    "org.apache.derby.jdbc.EmbeddedDriver": ("derby", "org/apache/derby/iapi/jdbc/AutoloadedDriver.class"),
}
ENV_PLACEHOLDER = "${mule.env}"
# Names that the ${mule.env} pattern may match but that mark a file shared by every environment.
SHARED_FILE_NAMES = {"common", "shared", "global", "default", "defaults", "base", "application"}
# A file name with one of these words is an environment, whatever keys the file holds.
ENVIRONMENT_NAME = re.compile(
    r"(?:^|[^a-z])(?:dev|develop|development|local|test|tests|testing|tst|munit|ci|sit|int|qa|uat|acc|acceptance|"
    r"stage|staging|stg|pre|preprod|prod|production|prd|live|sandbox|sbx|demo|perf|dr)(?:$|[^a-z])",
    re.IGNORECASE,
)
# The end of the name of a file that only adds to or shows another one, such as dev.local.yaml or prod.example.yaml.
ADDED_FILE = re.compile(
    r"\.(?:local|overrides?|secrets?|secure|defaults?|examples?|samples?|templates?|bak|backup|old|orig)$",
    re.IGNORECASE,
)
# Environments for real data. A name such as demo or sandbox says nothing about that.
LASTING_ENVIRONMENT = re.compile(
    r"(?:^|[^a-z])(?:uat|acc|acceptance|stage|staging|stg|pre|preprod|prod|production|prd|live|dr)(?:$|[^a-z])",
    re.IGNORECASE,
)
# The first line of a RAML document, and the version of an OpenAPI or AsyncAPI one.
DOCUMENT = re.compile(r"\A\ufeff?#%RAML|^[\"']?(?:openapi|swagger|asyncapi)[\"']?\s*:\s*[\"']?\d", re.MULTILINE)
SECRET_NAME = re.compile(
    r"(password|passwd|passphrase|passcode|pwd|secret|secretkey|apikey|privatekey|accesskey|token|credentials?)$"
)
PASS_WORD = re.compile(r"(?:^|[^A-Za-z])pass$|[^A-Za-z]PASS$|Pass$")  # db_pass and dbPass; not dbbypass, basePath
# Keys whose last segment is only "key", such as encrypt.key or mule.key: the two last segments name a secret.
KEY_NAME = re.compile(
    r"(mule|secure|encrypt|encryption|decrypt|decryption|signing|master|vault|kms|api|client|private|access|secret)key$"
)
# Deployment sections of the mule-maven-plugin whose <secureProperties> the platform encrypts before it stores them.
ENCRYPTING_DEPLOYMENTS = ("cloudhub2Deployment", "runtimeFabricDeployment")
# Values that name a file, a URL, a path with a query string or a sentence, not a secret. A Base64 secret has no
# "?" before its end, so "/?name=" marks a path such as "sap/opu/odata/srv/?sap-client=100".
NOT_SECRET = re.compile(
    r"://|topic|queue|endpoint|(?<![A-Za-z])(?:url|path)|^classpath:|\.(pem|key|p12|jks|pfx|crt|cer)$|\s\S*\s|/\?[A-Za-z_][\w.-]*=",
    re.IGNORECASE,
)
HEXADECIMAL = re.compile(r"[0-9a-f]{32,}|[0-9A-F]{32,}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
KEY_ID = re.compile(r"(?:kms|vault)\W*key$", re.IGNORECASE)  # a UUID there is the name of a key, not the key
PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\s*[A-Za-z0-9+/]")
# The password in a JDBC URL, as a parameter: a literal one, not ${...}, and not the one of a test database.
URL_PASSWORD = re.compile(r"jdbc:\S*?[;?&](?:password|pwd)=([^;&\s$<*]+)(?:[;&\s]|$)", re.IGNORECASE)
LOCAL_URL = re.compile(r"localhost|127\.0\.0\.1|jdbc:h2:|jdbc:derby:|jdbc:hsqldb:", re.IGNORECASE)
SUMMARY_MIN = 5  # an environment file that lacks this many keys, and at least half, gets one finding
PLACEHOLDER = re.compile(r"(?<!\\)\$\{([^}]+)\}")  # \${key} is text (measured on Mule 4.9.22)
BLOCK_SCALAR = re.compile(r"[|>][-+0-9]*")
# Mule decodes ![...] with org.mule.runtime.core.api.util.Base64, which rejects other characters
# (measured on mule-core 4.9.6: "Bad Base64 input character" for _, < and -). It stops at the padding, so only the
# text before the first = is read. Whitespace is left alone.
NOT_BASE64 = re.compile(r"[^A-Za-z0-9+/\s]")
# p('key') and p ('key'), over several lines too; a key with $(...) in it is not known here.
P_CALL = re.compile(r"""(?<![\w.$])p\s*\(\s*(['"`])((?:[^'"`$\\]|\$(?!\())+)\1\s*\)""")
# Scalars that YAML 1.1 (SnakeYAML, which Mule uses) reads as something other than a string.
NOT_STRING = [
    re.compile(r"(?:yes|Yes|YES|no|No|NO|true|True|TRUE|false|False|FALSE|on|On|ON|off|Off|OFF)"),
    re.compile(r"(?:~|null|Null|NULL)"),
    re.compile(
        r"[-+]?0b[0-1_]+|[-+]?0[0-7_]+|[-+]?(?:0|[1-9][0-9_]*)|[-+]?0x[0-9a-fA-F_]+|[-+]?[1-9][0-9_]*(?::[0-5]?[0-9])+"
    ),
    re.compile(
        r"[-+]?(?:\.[0-9]+|[0-9][0-9_]*\.[0-9_]*)(?:[eE][-+]?[0-9]+)?|[-+]?[0-9][0-9_]*[eE][-+]?[0-9]+"
        r"|[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)"
    ),
    re.compile(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
        r"|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:[Tt]|[ \t]+)[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]*)?"
        r"(?:[ \t]*(?:Z|[-+][0-9]{1,2}(?::[0-9]{2})?))?"
    ),
]
RESERVED = set("@`%,]}")  # a YAML value without quotes cannot start with these
KEY_NOT_TEXT = (
    "YAML reads the key as a number, boolean, null or date, not as text, and Mule does not start with this file "
    '("java.lang.Integer cannot be cast to class java.lang.String", or the same for java.lang.Boolean, measured on '
    'Mule 4.9.22). Write the key in double quotes, such as "404": or "no":'
)
# A quote opens a quoted text only at the start of a key or a value, not inside a text.
QUOTE_OPENS = re.compile(r"(?:^|: |- |[\[{,])[ \t]*$")
NO_SPACE = re.compile(r" *[\w.-]+:(?!//)\S")  # a nested entry without the space after the colon
# The escapes that SnakeYAML knows in double quotes; a backslash that starts none of them matches alone.
ESCAPE = re.compile(r'\\(?:[0abt\tnvfre "\\N_LP\n]|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})|\\')
BYTE_ORDER_MARK = "\ufeff"
NOT_PRINTABLE = re.compile("[^\x09\x0a\x0d\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
START_SUITE = """<?xml version="1.0" encoding="UTF-8"?>
<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
 http://www.mulesoft.org/schema/mule/munit http://www.mulesoft.org/schema/mule/munit/current/mule-munit.xsd">
  <munit:config name="project-check-start.xml"/>
  <munit:test name="project-check-start" description="The application started.">
    <munit:execution><logger level="DEBUG" message="project-check start"/></munit:execution>
  </munit:test>
</mule>
"""


@dataclass
class Finding:
    severity: str
    rule: str
    message: str
    file: str | None = None
    line: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"check": CHECK, **self.__dict__}


@dataclass
class PropertyFile:
    path: Path
    keys: dict[str, int] = field(default_factory=dict)  # effective key -> line
    values: dict[str, str] = field(default_factory=dict)  # effective key -> value as written (quotes removed)
    partial: bool = False  # anchors, aliases or merge keys: the keys read here may not be all of them


@dataclass
class Source:
    """One <configuration-properties> or <secure-properties:config>: a file per environment, or one static file."""

    pattern: str
    secure: bool
    config: str
    placeholder: str = ENV_PLACEHOLDER  # the property that selects the environment, such as ${mule.env}
    encrypted: bool = False  # fileLevelEncryption: the whole file is encrypted text, not YAML or properties
    files: dict[str, PropertyFile] = field(default_factory=dict)  # environment -> file ("*" for a static file)

    @property
    def static(self) -> bool:
        return self.placeholder not in self.pattern


class UsageError(Exception):
    """The command line or the project cannot be checked."""


# ---------------------------------------------------------------- YAML


def _strip_comment(text: str) -> str:
    quote = None
    escaped = False
    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\" and quote == '"':
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"" and QUOTE_OPENS.search(text, 0, index):  # not the apostrophe of a text such as don't
            quote = char
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip(" ")
    return text.rstrip(" ")


def _closing(value: str) -> int:
    """Index of the quote that closes a quoted value, or -1."""
    quote, index = value[0], 1
    while index < len(value):
        char = value[index]
        if quote == '"' and char == "\\":
            index += 2
            continue
        if char == quote:
            if quote == "'" and value[index + 1 : index + 2] == "'":
                index += 2  # '' is a quote inside a single-quoted value
                continue
            return index
        index += 1
    return -1


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _split(text: str) -> tuple[str, str] | None:
    """Split 'key: value' outside quotes; None when the line is not a mapping entry. A tab after the colon stays."""
    if text[:1] in "'\"":
        end = _closing(text)
        match = re.match(r"[ \t]*:(?:[ \t](.*)|$)", text[end + 1 :]) if end > 0 else None
        return (text[1:end], (match.group(1) or "").strip(" ")) if match else None
    match = re.match(r"(.+?)[ \t]*:(?:(?=[ \t])(.*)|$)", text)
    return (match.group(1), (match.group(2) or "").strip(" ")) if match else None


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith(("- ", "-\t"))


@dataclass
class _Value:
    """A value as YAML reads it."""

    text: str  # as written, without its quotes
    last: int = 0  # the last line that it uses
    problem: str = ""  # why YAML cannot read it
    typed: bool = False  # a number, a boolean, a null or a date, which Mule does not accept
    node: Any = None  # an inline list or map: a list or a dict of _Value


def _plain(text: str, anchors: set[str] | None = None) -> _Value:
    """A value or a key without quotes. The problems never name the value: it can be a secret."""
    if text[:1] == "!":
        if text == "!!str" or text.startswith("!!str "):
            return _Value(text[5:].strip())
        what = "An encrypted value ![...] needs quotes: without them" if text[:2] == "![" else "Without quotes"
        return _Value(text, problem=f"{what}, YAML reads the ! as the start of a tag")
    if text[:1] == "*" and text[1:] not in (anchors or ()):
        return _Value(text, problem="Without quotes, YAML reads the * as an alias, and the file has no such anchor")
    if text[:1] in RESERVED or (text[:1] in ("-", "?", ":") and text[1:2] in ("", " ", "\t")):
        return _Value(text, problem=f"A value without quotes cannot start with {text[0]}")
    if re.search(r":(?:[ \t]|$)", text):
        return _Value(text, problem="A value without quotes cannot hold a colon and a space, or end with a colon")
    return _Value(text, typed=any(pattern.fullmatch(text) for pattern in NOT_STRING))


class _Flow:
    """Reads an inline list [a, "b"] or map {a: b}, which can continue on the next lines."""

    def __init__(self, text: str) -> None:
        self.text, self.at = text, 0

    def _next(self) -> str:
        """The next character that is not a blank or a line end; a tab there stops YAML."""
        while self.text[self.at : self.at + 1] in (" ", "\n"):
            self.at += 1
        if self.at == len(self.text):
            raise ValueError("The inline list or map is not closed")
        return self.text[self.at]

    def read(self) -> _Value:
        char = self._next()
        if char in "[{":
            self.at += 1
            return self._list() if char == "[" else self._map()
        if char in "'\"":
            end = _closing(self.text[self.at :])
            if end < 0:
                raise ValueError("A quoted text in the inline list or map is not closed")
            value = _quoted(self.text[self.at : self.at + end + 1])
            self.at += end + 1
        else:
            match = re.compile(r"(?:[^,\[\]{}:]|:(?![\s,\[\]{}]|$))*").match(self.text, self.at)
            value = _plain(re.sub(r"\s*\n\s*", " ", match.group(0)).strip(" ") if match else "")
            self.at = match.end() if match else self.at
            value.typed = value.typed or not value.text
        if value.problem:
            raise ValueError(value.problem)
        return value

    def _more(self, end: str) -> bool:
        """After an item: whether another one can follow, or the list or map ends."""
        char = self._next()
        if char not in (",", end):
            raise ValueError(f"The inline list or map needs a comma or {end} after each item")
        self.at += 1
        return char == ","

    def _list(self) -> _Value:
        items: list[_Value] = []
        more = True
        while more and self._next() != "]":
            if self._next() == ",":
                raise ValueError("The inline list has an empty item")
            items.append(self.read())
            if self._next() == ":":  # [a: b] is a list with a map
                self.at += 1
                self.read()
                items[-1] = _Value("", node={})
            more = self._more("]")
        self.at += more  # the ] after a trailing comma, or of an empty list
        return _Value("", node=items)

    def _map(self) -> _Value:
        items: dict[str, _Value] = {}
        more = True
        while more and self._next() != "}":
            quoted, key = self._next() in "'\"", self.read()
            value = _Value("", typed=True)  # a key without a value is null
            if self._next() == ":":
                self.at += 1
                value = value if self._next() in ",}" else self.read()
            if key.typed and not quoted:
                raise ValueError(KEY_NOT_TEXT)
            items[key.text] = value
            more = self._more("}")
        self.at += more
        return _Value("", node=items)


def _quoted(text: str) -> _Value:
    """A closed quoted value, with its quotes."""
    content = text[1:-1]
    if text[0] == '"' and "\\" in [match.group(0) for match in ESCAPE.finditer(content)]:
        problem = "In double quotes a backslash starts an escape such as \\n, and YAML does not know this one: write "
        return _Value(content, problem=problem + "\\\\, or put the value in single quotes")
    return _Value(content)


def _read_value(value: str, lines: list[str], number: int, indent: int, anchors: set[str]) -> _Value:
    """The value that starts with this text on a line, and may continue on the next ones. indent: that of its key."""
    if value[0] in "|>":
        if not BLOCK_SCALAR.fullmatch(value):
            return _Value(value, number, f"Without quotes, YAML reads the {value[0]} as the start of a block of text")
        last = number
        first = next((_indent(line) for line in lines[number:] if line.strip(" ")), 0)
        least = indent + 1 if re.search(r"\d", value) else max(first, indent + 1)  # the first line sets the indent
        while last < len(lines) and (not lines[last].strip(" ") or _indent(lines[last]) >= least):
            last += 1
        body = [line[min(max(first, indent + 1), _indent(line)) :] for line in lines[number:last]]
        return _Value(("\n" if value[0] == "|" else " ").join(body).strip(), last)  # close to what Mule reads
    if value[0] in "'\"":
        end = _closing(value)
        if end < 0:
            value = "\n".join([value, *lines[number:]])
            end = _closing(value)
        if end < 0:
            return _Value(value[1:], number, "The quoted value is not closed")
        result = _quoted(value[: end + 1])
        result.last = number + value.count("\n", 0, end)
        rest = _strip_comment(value[end + 1 :].partition("\n")[0])
    elif value[0] in "[{":
        size = 0  # how many of the next lines: all of them for every inline list took minutes in a long file
        while True:
            flow = _Flow("\n".join([value, *map(_strip_comment, lines[number : number + size])]))
            try:
                result = flow.read()
                break
            except ValueError as err:
                if number + size >= len(lines) or "not closed" not in str(err):
                    return _Value(value, number, str(err))
                size = size * 4 + 1
        result.text = flow.text[: flow.at]
        result.last = number + result.text.count("\n")
        rest = flow.text[flow.at :].partition("\n")[0]
    else:
        parts, last = [value.strip(" \t")], number
        ended = _strip_comment(lines[number - 1]) != lines[number - 1].rstrip(" ")  # a comment ends the value
        for index in range(number, len(lines)):
            text = _strip_comment(lines[index])
            tab = text.lstrip(" ").startswith("\t")  # YAML refuses it: read_yaml reports the line
            if lines[index].strip(" ") and (ended or not text or tab or _indent(text) <= indent):
                break
            if text:
                parts.append(text.strip(" \t"))
                last, ended = index + 1, text != lines[index].rstrip(" ")
        found = [_plain(part, anchors) for part in parts]
        result = _plain(" ".join(parts), anchors)
        result.problem = found[0].problem or result.problem
        result.last = last
        return result
    if rest.strip(" ") and not result.problem:
        result.problem = "The value has text or a tab after its end"
    return result


def read_yaml(path: Path, project: Path) -> tuple[PropertyFile, list[Finding]]:
    """Read the keys of a property file as Mule sees them, and the problems that stop Mule or hide a value."""
    result = PropertyFile(path)
    findings: list[Finding] = []
    relative = path.relative_to(project).as_posix()

    def syntax(message: str, line: int) -> None:
        findings.append(Finding("error", "yaml-syntax", message, relative, line))

    def tab(message: str, line: int) -> None:
        findings.append(Finding("error", "yaml-tab", message, relative, line))

    def not_text(message: str, line: int) -> None:
        findings.append(Finding("error", "yaml-type", message, relative, line))

    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        return result, [Finding("error", "yaml-syntax", f"The file cannot be read: {err}.", relative)]
    if content.startswith(BYTE_ORDER_MARK):
        findings.append(_mark_finding(relative))
        content = content[1:]
    lines = content.splitlines()
    control = NOT_PRINTABLE.search(content)
    if control:
        code = f"U+{ord(control.group(0)):04X}"
        syntax(f"The control character {code}: Mule cannot read the file.", _line_at(content, control))
    anchors = set(re.findall(r"&([^\s,\[\]{}]+)", content))
    stack: list[tuple[int, str]] = []  # (indent, key) of the open parents
    levels: list[int] = []  # the indents of the open maps
    seen: dict[tuple[str, ...], int] = {}  # (parents..., key) -> line, for every key written (maps included)
    flat: dict[str, int] = {}  # full dotted name -> line of the value that set it
    until = 0  # last line of a value that spans several lines
    list_key: str | None = None  # the key whose block list (- item) is being read
    list_at = 0  # the indent of its items
    marker = 0  # the line of a --- without content after it
    reported_lists: set[str] = set()
    misplaced = False  # one wrong indentation explains the ones after it

    def structure(message: str, line: int) -> None:
        nonlocal misplaced
        if not misplaced:
            syntax(message + " Mule cannot read the file.", line)
        misplaced = True

    def store(name: str, value: _Value, line: int) -> None:
        """Keep a value and report what stops Mule; an inline map gives one key for each value in it."""
        if isinstance(value.node, dict):
            for key, inner in value.node.items():
                store(f"{name}.{key}", inner, line)
            return
        result.keys[name] = flat[name] = line
        result.values[name] = value.text
        if value.typed:
            report_type(name, line)
        elif isinstance(value.node, list) and (
            not value.node or any(item.typed or item.node is not None for item in value.node)
        ):
            findings.append(_list_finding(name, relative, line))

    def report_type(name: str, line: int) -> None:
        findings.append(_type_finding(name, "a value without quotes", relative, line))

    for number, raw in enumerate(lines, start=1):
        if number <= until:
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip(" \t"))]:
            tab("A tab character: Mule cannot read the file. Use spaces.", number)
            continue
        text = _strip_comment(raw)
        if text.strip() == "---":
            stack, levels, marker = [], [], number
            continue
        if not text.strip() or text.strip() == "...":
            continue
        marker = 0
        indent = _indent(text)
        body = text.strip(" ")
        if list_key is not None and indent > list_at:
            if list_key not in reported_lists:  # else the rest of an item that is a map or a list
                structure("This line is indented more than the list item before it.", number)
            continue
        if _is_item(body):
            if list_key is None or indent != list_at:
                structure("This list item does not belong to a key at this indentation.", number)
                continue
            item = body[1:].strip(" ")
            value = _Value("", number, node={})  # an item that is empty, a list or a map
            if item and not _is_item(item) and (item[0] in "[{" or _split(item) is None):
                value = _read_value(item, lines, number, list_at, anchors)
            until = value.last
            if value.problem:
                syntax(f"An item of '{list_key}' stops Mule: {value.problem}.", number)
            elif (value.typed or value.node is not None) and list_key not in reported_lists:
                reported_lists.add(list_key)
                findings.append(_list_finding(list_key, relative, number))
            continue
        list_key = None
        entry = _split(body)
        if entry is None:
            syntax("This line is not a 'key: value' entry.", number)
            continue
        key, value_text = entry
        if "\t" in value_text[:1]:
            tab("A tab character after the colon: Mule cannot read the file. Use a space.", number)
            value_text = value_text.strip(" \t")
        if key == "<<" or (value_text and value_text[0] == "&"):
            result.partial = True  # anchors and aliases: not followed
            if key == "<<":
                continue
            value_text = value_text.partition(" ")[2].strip(" ")
        while len(levels) > 1 and levels[-1] > indent:
            levels.pop()
        if levels and levels[-1] != indent:
            structure("This line is indented differently from the keys around it.", number)
        if not levels or levels[-1] < indent:
            levels.append(indent)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        node = (*(k for _, k in stack), key)
        full = ".".join(node)
        if body[0] not in "'\"":
            plain_key = _plain(key.rstrip(":"))
            if body[0] in "[{|>" or plain_key.problem:
                syntax(f"'{key}' cannot be a key without quotes. Write it in double quotes.", number)
            elif plain_key.typed and (key not in ("~", "null", "Null", "NULL") or (value_text and not stack)):
                not_text(f"'{full}' has a key without quotes: {KEY_NOT_TEXT}.", number)
        if node in seen:
            earlier = seen[node]
            dropped = [k for k in result.keys if k.startswith(full + ".")]
            detail = " The later block replaces the whole earlier block, so its other keys are gone." if dropped else ""
            findings.append(
                Finding(
                    "error",
                    "yaml-duplicate",
                    f"'{full}' is written twice under the same parent (line {earlier} and here); the later one "
                    f"wins.{detail}",
                    relative,
                    number,
                )
            )
            for name in [k for k in result.keys if k == full or k.startswith(full + ".")]:
                del result.keys[name]
                result.values.pop(name, None)
                flat.pop(name, None)
            for child in [k for k in seen if k[: len(node)] == node and len(k) > len(node)]:
                del seen[child]
        elif full in flat:
            findings.append(
                Finding(
                    "warning",
                    "yaml-duplicate",
                    f"'{full}' is set twice, once as a nested key and once as a dotted key (line {flat[full]} and "
                    "here). Keep one.",
                    relative,
                    number,
                )
            )
        seen[node] = number
        start = number
        if not value_text:
            following = next((n for n in range(number, len(lines)) if _strip_comment(lines[n]).strip()), None)
            nxt = _strip_comment(lines[following]) if following is not None else ""
            deeper = _indent(nxt) > indent
            if _is_item(nxt.strip(" ")) and _indent(nxt) >= indent:
                result.keys[full] = flat[full] = number  # a list
                list_key, list_at = full, _indent(nxt)
                continue
            if deeper and (NO_SPACE.match(nxt) or (nxt.strip(" ")[0] not in "[{" and _split(nxt.strip(" ")))):
                stack.append((indent, key))
                levels.append(_indent(nxt))
                continue
            if deeper and following is not None and "\t" not in nxt[: len(nxt) - len(nxt.lstrip())]:
                start, value_text = following + 1, nxt.strip(" ")  # the value is on the next line
            else:
                findings.append(_type_finding(full, "an empty value (null)", relative, number))
                result.keys[full] = flat[full] = number
                continue
        value = _read_value(value_text, lines, start, indent, anchors)
        until = value.last
        if value.problem:
            syntax(f"Mule cannot read the value of '{full}'. {value.problem}.", start)
        store(full, value, start)
        if value_text[0] == "*":
            result.partial = True
            result.values.pop(full, None)  # the value stands at the anchor
    if marker:
        not_text("The document after --- is empty, which Mule reads as null. Remove the ---.", marker)
    return result, findings


def _line_at(text: str, match: re.Match[str]) -> int:
    return len((text[: match.start()] + "x").splitlines())


def read_properties(path: Path, project: Path) -> tuple[PropertyFile, list[Finding]]:
    """Read the keys of a .properties file (key=value or key: value)."""
    result = PropertyFile(path)
    try:
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = path.read_text(encoding="latin-1")  # Mule 4.9.22 loads such a file
    except OSError:
        return result, []
    findings = [_mark_finding(path.relative_to(project).as_posix())] if content.startswith(BYTE_ORDER_MARK) else []
    for number, raw in enumerate(content.removeprefix(BYTE_ORDER_MARK).splitlines(), start=1):
        text = raw.strip()
        if not text or text[0] in "#!":
            continue
        key, _, value = _pair(text)
        result.keys[key] = number
        result.values[key] = value
    try:
        exact = read_property_keys(path)  # Java's rules: escapes and continued lines
    except (OSError, ValueError):
        findings.append(_unicode_finding(path.relative_to(project).as_posix(), content))
        return result, findings
    if findings:
        return result, findings  # the mark is part of the first key there
    for key in [k for k in result.keys if k not in exact]:
        del result.keys[key]
        result.values.pop(key, None)
    for key in exact - set(result.keys):
        result.keys[key] = 1  # the line is not known for an escaped or continued key
    return result, findings


def _read_file(path: Path, project: Path) -> tuple[PropertyFile, list[Finding]]:
    return (read_yaml if path.suffix in (".yaml", ".yml") else read_properties)(path, project)


def _pair(text: str) -> tuple[str, str, str]:
    match = re.match(r"([^=:\s]+)\s*[=:\s]\s*(.*)", text)
    return (match.group(1), "=", match.group(2)) if match else (text, "", "")


def _mark_finding(file: str) -> Finding:
    return Finding(
        "error",
        "property-bom",
        "The file starts with a byte order mark (BOM), an invisible character that some editors write. Mule does not "
        "find the first key of the file, nor any key under it (measured on Mule 4.9.22 with a YAML and a .properties "
        "file). Save the file as UTF-8 without BOM.",
        file,
        1,
    )


def _unicode_finding(file: str, content: str) -> Finding:
    """The only reason why Java refuses a .properties file. The message does not show the value: it can be a secret."""
    bad = re.compile(r"(?<!\\)(?:\\\\)*\\u(?![0-9A-Fa-f]{4})")
    lines = enumerate(content.splitlines(), start=1)
    return Finding(
        "error",
        "properties-syntax",
        'Mule cannot read the file: \\u starts a Unicode escape and needs four hexadecimal digits after it ("Malformed '
        '\\uxxxx encoding", measured on Mule 4.9.22: the application does not start). A backslash in a value, such as '
        "in a Windows path, is written twice, or use /.",
        file,
        next((number for number, text in lines if text.strip()[:1] not in ("#", "!", "") and bad.search(text)), None),
    )


def _list_finding(key: str, file: str, line: int) -> Finding:
    # Like _type_finding, the message never names the value.
    return Finding(
        "error",
        "yaml-type",
        f"'{key}' is a list with an item that is not text: one that YAML reads as a number, boolean, null or date, "
        'or a map or another list. An empty list counts too. Mule does not start with this file ("List of complex '
        'objects are not supported as property values", or for a map "Configuration properties does not support type '
        'a list of complex types", measured on Mule 4.9.22). Only a null item after a text item does not stop it: the '
        'value then holds the word null, such as "x,null". Write each item as text in double quotes; such a list is '
        "read as one text value with the items joined by commas.",
        file,
        line,
    )


def _type_finding(key: str, kind: str, file: str, line: int) -> Finding:
    # The message names the kind of value, never the value: a secure properties file can hold a secret.
    return Finding(
        "error",
        "yaml-type",
        f"'{key}' has {kind}, which YAML reads as a number, boolean, null or date, not as text. Mule does not start "
        'with this file ("YAML configuration properties only supports string values"). Write it in double quotes.',
        file,
        line,
    )


# ---------------------------------------------------------------- configuration


def _parse(path: Path) -> ET.Element | None:
    try:
        return ET.parse(path).getroot()  # noqa: S314  # the project's own files, read only
    except XML_ERRORS:
        return None  # check_unread_configs names it; mule_lint and mule_validate say what is wrong


def _configs(project: Path) -> list[tuple[Path, ET.Element]]:
    """The configuration files in src/main/mule and the local files they import, recursively."""
    mule = project / "src" / "main" / "mule"
    resources = project / "src" / "main" / "resources"
    paths = sorted(mule.rglob("*.xml")) if mule.is_dir() else []
    found = [(path, root) for path, root in ((p, _parse(p)) for p in paths) if root is not None]
    seen = {path.resolve() for path in paths}
    index = 0
    while index < len(found):  # imported files can import other files
        for element in found[index][1].iter(CORE + "import"):
            name = element.get("file", "")
            local = None if not name or "${" in name else local_file(project, (resources, mule), name)
            if local is None or local.resolve() in seen:
                continue
            seen.add(local.resolve())
            root = _parse(local)
            if root is not None:
                found.append((local, root))
        index += 1
    return found


def check_unread_configs(project: Path, configs: list[tuple[Path, ET.Element]]) -> list[Finding]:
    """A configuration file that cannot be read: the property files that it loads and the keys that it reads count in
    no check here, so the result must not look complete."""
    mule = project / "src" / "main" / "mule"
    read = {path for path, _ in configs}
    return [
        Finding(
            "warning",
            "config-unread",
            "This file cannot be read as XML, so the property files that it loads and the properties that it reads "
            "were not checked. mule_lint.py of the mule-flows skill says what is wrong with it.",
            path.relative_to(project).as_posix(),
        )
        for path in (sorted(mule.rglob("*.xml")) if mule.is_dir() else [])
        if path not in read
    ]


def environment_property(configs: list[tuple[Path, ET.Element]]) -> str:
    """The property whose value selects the property files: mule.env, or the one the file names use, such as env."""
    names: dict[str, int] = {}
    for _, root in configs:
        for element in root.iter():
            if element.tag in (CORE + "configuration-properties", SECURE + "config"):
                found = {m.group(1).strip() for m in PLACEHOLDER.finditer(element.get("file", ""))}
                if len(found) == 1:
                    name = found.pop()
                    names[name] = names.get(name, 0) + 1
    if not names or "mule.env" in names:
        return "mule.env"
    return max(sorted(names), key=lambda n: names[n])


def _pattern_regex(pattern: str, placeholder: str) -> re.Pattern[str]:
    first, *rest = [re.escape(part) for part in pattern.split(placeholder)]
    regex = first
    for index, part in enumerate(rest):
        regex += ("(?P<env>[A-Za-z0-9_][A-Za-z0-9_.-]*)" if index == 0 else "(?P=env)") + part
    return re.compile(regex)


def find_sources(
    project: Path, configs: list[tuple[Path, ET.Element]], placeholder: str = ENV_PLACEHOLDER
) -> tuple[list[Source], list[Finding], list[tuple[str, str]]]:
    """The property sources and their file per environment; each file goes to its most exact source."""
    sources: list[Source] = []
    findings: list[Finding] = []
    keys: list[tuple[str, str]] = []  # (property that holds the encryption key, configuration file)
    globals_: dict[str, str] = {}  # global-property name -> configuration file
    env_default = None  # the global-property value of the environment property: a real environment
    for path, root in configs:
        relative = path.relative_to(project).as_posix()
        for element in root.iter(CORE + "global-property"):
            globals_.setdefault(element.get("name", ""), relative)
            if element.get("name") == placeholder[2:-1].strip():
                env_default = element.get("value")
        for element in root.iter():
            secure = element.tag == SECURE + "config"
            if element.tag != CORE + "configuration-properties" and not secure:
                continue
            name = element.get("file", "")
            if not secure:
                findings += _file_name_findings(name, relative)
                # Mule 4.9.22 found config\dev.yaml on macOS too (measured): a folder separator
                name = name.replace("\\", "/").removeprefix("classpath:")
            name = re.sub(r"^(?:\./)+", "", name)
            whole = PLACEHOLDER.fullmatch(name)  # the property holds the whole name of the file
            if re.match(r"/|[A-Za-z]:", name):
                findings.append(
                    Finding(
                        "warning",
                        "property-files",
                        f"'{name}' is an absolute path, so Mule looks for it on its own machine and not in "
                        "src/main/resources (measured on Mule 4.9.22 for a name with a leading /), and its keys were "
                        "not checked. For a file of the application, write the path below src/main/resources.",
                        relative,
                    )
                )
                name = ""
            loadable = not whole and not PLACEHOLDER.search(name.replace(placeholder, ""))  # no other placeholder left
            if name and loadable and not any((s.pattern, s.secure) == (name, secure) for s in sources):
                encrypted = secure and element.get("fileLevelEncryption", "").strip().lower() not in ("", "false")
                sources.append(Source(name, secure, relative, placeholder, encrypted))
                if encrypted:
                    findings.append(
                        Finding(
                            "warning",
                            "secure-file",
                            f"'{name}' is encrypted as a whole file (fileLevelEncryption), so its keys and values "
                            "were not checked: a missing key or a missing secure:: prefix is not reported.",
                            relative,
                        )
                    )
            elif name and not loadable:
                findings.append(
                    Finding(
                        "warning",
                        "env-unknown",
                        f"'{name}' is chosen by a property other than {placeholder}, so its files are not checked."
                        if not whole
                        else f"The property in '{name}' holds the whole name of the file, so it is not checked.",
                        relative,
                    )
                )
            key = element.get("key")
            if secure and key is not None and PLACEHOLDER.fullmatch(key):
                keys.append((key[2:-1].strip(), relative))
            if secure and key is not None and not PLACEHOLDER.search(key):
                findings.append(
                    Finding(
                        "error",
                        "secure-key",
                        "The encryption key is written in the configuration. Read it from a property that the "
                        'platform sets, such as key="${mule.key}", and keep it out of every file of the project.',
                        relative,
                    )
                )
    for name, relative in keys:
        if name in globals_:
            findings.append(
                Finding(
                    "error",
                    "secure-key",
                    f"The encryption key property '{name}' is set by a global-property in {globals_[name]}, so the "
                    "key is stored in the application. Remove it: the platform passes the key, and the tests can get "
                    "theirs from the MUnit plugin configuration of pom.xml.",
                    relative,
                )
            )
    resources = project / "src" / "main" / "resources"
    static = {s.pattern for s in sources if s.static}
    for source in sources:
        if source.static and (resources / source.pattern).is_file():
            source.files["*"] = PropertyFile(resources / source.pattern)
    shared: set[str] = set()  # patterns that match only a file with a name such as common
    # A file for the tests only may live in src/test/resources; a file in src/main/resources wins.
    for folder in (resources, project / "src" / "test" / "resources"):
        for path in sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []:
            name = path.relative_to(folder).as_posix()
            if name in static:
                continue  # a file loaded for every environment is not an environment
            matches = []
            for source in [s for s in sources if not s.static]:
                match = _pattern_regex(source.pattern, source.placeholder).fullmatch(name)
                if match:
                    matches.append((len(source.pattern.replace(source.placeholder, "")), source, match.group("env")))
            exact = max((length for length, _, _ in matches), default=0)
            first = next((source.pattern for length, source, _ in matches if length == exact), "")
            for length, source, env in matches:
                if length != exact or source.pattern != first:  # the same name twice: a file that both elements load
                    continue
                if env.lower() not in SHARED_FILE_NAMES or env == env_default:
                    source.files.setdefault(env, PropertyFile(path))
                else:
                    shared.add(source.pattern)
    known = {env_default or ""} | _pom_values(project, placeholder[2:-1].strip())
    for source in [s for s in sources if not s.static and not s.encrypted]:
        source.files = _environment_files(project, source.files, known)
    if not any(source.files for source in sources if not source.static):  # else env-parity names each environment
        for source in sources:
            if not source.static and source.pattern not in shared:
                findings += _no_file_finding(project, source)
    for source in sources:
        if source.static and not source.files:
            findings += _no_file_finding(project, source)
    return sources, findings, keys


def _pom_values(project: Path, name: str) -> set[str]:
    """The values that pom.xml gives a property, such as mule.env in systemPropertyVariables of the MUnit plugin."""
    root = _parse(project / "pom.xml")
    if root is None:
        return set()
    return {(item.text or "").strip() for item in root.iter() if str(item.tag).rpartition("}")[2] == name}


def _is_document(path: Path) -> bool:
    """An API specification or a Kubernetes manifest beside the property files."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return bool(DOCUMENT.search(text)) or all(
        re.search(rf"^{key}:", text, re.MULTILINE) for key in ("apiVersion", "kind")
    )


def _environment_files(project: Path, files: dict[str, PropertyFile], known: set[str]) -> dict[str, PropertyFile]:
    """The files that hold an environment, from those that fit the pattern: ${mule.env}.yaml fits every YAML file.

    Left out are a document of another kind; a file such as dev.local.yaml or messages.en.yaml, but not prod.eu.yaml,
    that holds less than half of the keys of each environment with a plain name; and a file that has no key in common
    with any other, when others have, unless its name says that it is an environment.
    """
    files = {env: file for env, file in files.items() if not _is_document(file.path)}
    keys = {env: set(_read_file(file.path, project)[0].keys) for env, file in files.items()}
    plain = [env for env in files if "." not in env and keys[env]]
    for env in [env for env in files if "." in env and env not in known and plain]:
        region = ENVIRONMENT_NAME.search(env) and not ADDED_FILE.search(env)
        if not region and all(2 * len(keys[env] & keys[other]) < len(keys[other]) for other in plain):
            del files[env]
    related = {a for a in files for b in files if a != b and keys[a] & keys[b]}
    return {
        env: file
        for env, file in files.items()
        if env in related or not related or not keys[env] or env in known or ENVIRONMENT_NAME.search(env)
    }


def _file_name_findings(name: str, config: str) -> list[Finding]:
    """What Mule 4.9.22 refused in the file name of configuration-properties (secure-properties: not measured)."""
    problems = []
    if name.startswith("classpath:"):
        problems.append("Mule takes classpath: as a part of the name and finds no file. Remove it")
    if re.search(r"\\\$\{", name):
        problems.append(
            "the backslash before ${ makes it plain text, so Mule looks for a file with ${ in its name. Write /"
        )
    if not name.endswith((".yaml", ".properties", "}")):  # "}": the property holds the ending
        problems.append('it must end in .yaml or .properties ("must end with yaml or properties extension")')
    return [
        Finding(
            "error",
            "file-name",
            f"configuration-properties cannot load '{name}': {problem}. Measured on Mule 4.9.22: the application does "
            "not start.",
            config,
        )
        for problem in problems
        if name
    ]


def _no_file_finding(project: Path, source: Source) -> list[Finding]:
    """A property file that is nowhere: its keys were not checked, and Mule does not start without it."""
    folders = [project.joinpath("src", part, "resources") for part in ("main", "test")]
    regex = _pattern_regex(source.pattern, source.placeholder)
    if any((folder / source.pattern).is_file() for folder in folders) or _in_jars(project, regex):
        return []
    last = _pattern_regex(source.pattern.rpartition("/")[2], source.placeholder)
    near = [
        path.relative_to(folder).as_posix()
        for folder in folders
        if folder.is_dir()
        for path in sorted(folder.rglob("*"))
        if path.suffix in (".yaml", ".yml", ".properties") and last.fullmatch(path.name)
    ]
    hint = f" Files with such a name elsewhere: {', '.join(near[:3])}." if near else ""
    effect = (
        "A plugin of the POM or of a parent POM writes files into src/main/resources when the build runs: run this "
        "check again after a build."
        if build_writes(project, "resources")
        else "Unless the runtime supplies the file, the application does not start."
    )
    return [
        Finding(
            "warning",
            "property-files",
            f"'{source.pattern}' matches no file in src/main/resources, src/test/resources or a dependency jar in the "
            f"local Maven repository, so its keys were not checked. {effect}{hint}",
            source.config,
        )
    ]


def _in_jars(project: Path, regex: re.Pattern[str]) -> bool:
    """Whether a dependency holds a file with this name, or is not in the local Maven repository to look."""
    if missing_parent(project):
        return True
    for jar in dependency_jars(project):
        with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jar) as archive:
            if any(regex.fullmatch(name) for name in archive.namelist()):
                return True
    return False


DW_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)|//[^\n]*", re.DOTALL)
DW_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
DW_LINE_COMMENT = re.compile(r"(^|\s)//[^\n]*")
DW_REGEX = re.compile(r"/(?![\s/*])(?:[^/\\\n]|\\.)+/")
DW_BEFORE_REGEX = re.compile(r"(?:^|[(\[{,:=]|[A-Za-z_]\s)\s*$")
DW_PLAIN = re.compile(r"[^'\"`/()\[\]{}p]+")
XML_PART = re.compile(
    r"<!--.*?-->|<!\[CDATA\[(?P<data>.*?)\]\]>|<[^>\"'/!?](?P<tag>(?:[^>\"']|\"[^\"]*\"|'[^']*')*)>|<[^>]*>"
    r"|(?P<text>[^<]+)",
    re.DOTALL,
)
XML_ATTRIBUTE = re.compile(r"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
XML_ENTITY = re.compile(r"&(?:#\d+|#x[0-9A-Fa-f]+|lt|gt|amp|quot|apos);")
SCRIPTS = ("set-payload", "set-variable", "set-attributes")  # the elements of ee:transform that hold a script as text
BARE_EXPRESSIONS = ("expression", "collection")  # attributes that take an expression also without #[...]


_Calls = tuple[list[tuple[str, str, int]], int]


def _p_calls(code: str, at: int, end: str = "", texts: dict[int, _Calls] | None = None) -> _Calls:
    """The p('key') calls in DataWeave code from an index on: (key, "p" or "p-default", index), and the index of the
    bracket that ends the code, if one does. Texts, comments and regular expressions hold no calls, but $(...) in a
    text does. texts: what _text_calls gave per index; reading a text again at each level takes exponential time."""
    texts = {} if texts is None else texts
    calls: list[tuple[str, str, int]] = []
    depth = 0
    while at < len(code):
        plain, char = DW_PLAIN.match(code, at), code[at]
        if plain:
            at = plain.end()
        elif char in "'\"`":
            if at not in texts:
                texts[at] = _text_calls(code, at, texts)
            inside, at = texts[at]
            calls += inside
        elif char == "/":
            skipped = DW_COMMENT.match(code, at)
            if not skipped and DW_BEFORE_REGEX.search(code[max(0, at - 20) : at]):
                skipped = DW_REGEX.match(code, at)
            at = skipped.end() if skipped else at + 1
        elif char == "p":
            call = P_CALL.match(code, at)
            if call:
                default = re.compile(r"\s*default\b").match(code, call.end())
                calls.append((call.group(2).strip(), "p-default" if default else "p", at))
            at = call.end() if call else at + 1
        elif char == end and not depth:
            return calls, at
        else:
            depth += 1 if char in "([{" else -1
            at += 1
    return calls, at


def _text_calls(code: str, start: int, texts: dict[int, _Calls]) -> _Calls:
    """The calls in $(...) of the DataWeave text that starts at an index, and the index after the text."""
    calls: list[tuple[str, str, int]] = []
    at = start + 1
    while at < len(code):
        if code[at] == code[start]:
            return calls, at + 1
        if code.startswith("$(", at):
            inside, at = _p_calls(code, at + 2, ")", texts)
            calls += inside
        at += 2 if code[at : at + 1] == "\\" else 1
    return [], start + 1  # not closed: not a text


def _reads(value: str, *, script: bool = False) -> list[tuple[str, str, int]]:
    """(key, kind, index) of each ${key} and p('key') that Mule reads in an attribute or a text of an XML file.

    Mule replaces ${key} first, also in a DataWeave comment (measured on 4.9.22). p() counts only in DataWeave: a whole
    script, or #[...] in a text.
    """
    found = [(m.group(1).strip(), "placeholder", m.start()) for m in PLACEHOLDER.finditer(value)]
    if script:
        return found + _p_calls(value, 0)[0]
    at = value.find("#[")
    while at >= 0:
        calls, end = _p_calls(value, at + 2, "]")
        found += calls
        at = value.find("#[", end)
    return found


def _xml_reads(text: str) -> list[tuple[str, str, int]]:
    """(key, kind, line) of each property that a configuration file reads."""

    def decode(entity: re.Match[str]) -> str:
        return html.unescape(entity.group(0)).replace("\n", " ").replace("\r", " ")  # keeps the line numbers

    found = []
    element = ""
    for part in XML_PART.finditer(text):
        values: list[tuple[int, str, bool]] = []  # (index, text, it is a DataWeave script)
        if part["tag"] is not None:
            element = text[part.start() + 1 : part.end()].split(None, 1)[0].rstrip("/>").rpartition(":")[2]
            for match in XML_ATTRIBUTE.finditer(text, part.start("tag"), part.end("tag")):
                group = 2 if match[2] is not None else 3
                value = XML_ENTITY.sub(decode, match[group])
                bare = match[1] in BARE_EXPRESSIONS and not value.lstrip().startswith("#[")
                values.append((match.start(group), value, bare))
        for name in ("data", "text"):
            if part[name] and not part[name].isspace():
                value = part[name] if name == "data" else XML_ENTITY.sub(decode, part[name])
                script = element in SCRIPTS and not value.lstrip().startswith("#[")
                values.append((part.start(name), value, script))
        for start, value, script in values:
            reads = _reads(value, script=script)
            line = text.count("\n", 0, start) + 1 if reads else 0
            found += [(key, kind, line + value.count("\n", 0, at)) for key, kind, at in reads]
    return found


def _property_reads(project: Path, configs: list[tuple[Path, ET.Element]]) -> list[tuple[str, str, str, int]]:
    """Every ${key} and p('key') in the configuration files and the DataWeave files: (key, kind, file, line). kind:
    "placeholder" (${key}), "p" (p('key')) or "p-default" (p('key') default ...)."""
    reads: list[tuple[str, str, str, int]] = []
    resources = project / "src" / "main" / "resources"
    scripts = sorted(resources.rglob("*.dwl")) if resources.is_dir() else []
    for path in [*(path for path, _ in configs), *scripts]:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if path.suffix == ".dwl":
            code = text
            for comment in (DW_BLOCK_COMMENT, DW_LINE_COMMENT):
                code = comment.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)
            found = [(m.group(1).strip(), "placeholder", m.start()) for m in PLACEHOLDER.finditer(code)]
            found = [(key, kind, text.count("\n", 0, at) + 1) for key, kind, at in found + _p_calls(text, 0)[0]]
        else:
            found = _xml_reads(text)
        relative = path.relative_to(project).as_posix()
        reads += [(key, kind, relative, line) for key, kind, line in sorted(found, key=lambda read: read[2])]
    return reads


def dynamic_ports(project: Path) -> set[str]:
    """Port properties that MUnit sets in tests (dynamicPorts) and the platform sets when deployed (http.port)."""
    try:
        text = (project / "pom.xml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    return {m.strip() for m in re.findall(r"<dynamicPort>([^<]+)</dynamicPort>", text)}


def global_properties(configs: list[tuple[Path, ET.Element]]) -> set[str]:
    return {e.get("name", "") for _, root in configs for e in root.iter(CORE + "global-property")}


def _secret_name(key: str) -> bool:
    """A property name that names a secret: its last segment, or its two last segments for one such as encrypt.key."""
    parts = key.split(".")
    last, two = (re.sub(r"[^a-z0-9]", "", "".join(p).lower()) for p in (parts[-1:], parts[-2:]))
    passes = PASS_WORD.search(parts[-1]) and "bypass" not in last
    return bool(SECRET_NAME.search(last) or KEY_NAME.search(two) or passes)


def _looks_generated(value: str) -> bool:
    """A literal that looks like a generated secret: 16 or more characters with lower and upper case and digits, or 32
    or more hexadecimal digits, also as a UUID."""
    text = value.strip()
    if HEXADECIMAL.fullmatch(text):
        dummy = "1234567" in text or len(set(text)) < 8 or not re.search("[a-fA-F]", text)
        return not dummy
    if text.startswith("{"):  # a JSON text, such as {"user": "...", "password": "..."}: each value in it
        return any(_looks_generated(inner) for inner in re.findall(r':\s*"([^"{]*)"', text))
    if "${" in text or "#[" in text or text.startswith("![") or NOT_SECRET.search(text):
        return False
    return len(text) >= 16 and all(re.search(p, text) for p in ("[a-z]", "[A-Z]", "[0-9]"))


def _holds_secret(value: str) -> bool:
    """A value that holds a secret whatever its key is named: a private key, or a password in a JDBC URL."""
    if PRIVATE_KEY.search(value):
        return True
    password = URL_PASSWORD.search(value)
    return bool(password and not LOCAL_URL.search(value) and len(password[1]) >= 8 and re.search(r"\d", password[1]))


def _plain_secrets(read: PropertyFile, relative: str) -> list[Finding]:
    """Keys named like a secret whose literal value looks generated, in a plain property file."""
    findings = []
    for key, value in read.values.items():
        named = _secret_name(key) and _looks_generated(value) and not (KEY_ID.search(key) and "-" in value)
        if named or _holds_secret(value):
            findings.append(
                Finding(
                    "warning",
                    "plain-secret",
                    f"'{key}' {'looks like' if named else 'holds'} a secret written in plain text, so it is stored "
                    "in the application and in its repository. Put it in a secure properties file as an encrypted "
                    "value, or let the platform or a secrets manager supply it, and change the secret if the "
                    "repository was shared.",
                    relative,
                    read.keys[key],
                )
            )
    return findings


def _value_reads(
    project: Path, sources: list[Source], environments: list[str], read: set[str]
) -> dict[str, dict[str, tuple[str, str, int]]]:
    """The properties that a value of a plain property file reads with ${...}, when the configuration reads that value,
    also through another one: {property: {environment: (key of the value, file, line)}}."""
    found: dict[str, dict[str, tuple[str, str, int]]] = {}
    for env in environments or ["*"]:
        files = [f for s in sources if not s.secure for name, f in s.files.items() if name in (env, "*")]
        queue, seen = sorted(read), set(read)
        while queue:
            key = queue.pop()
            for file in files:
                relative = file.path.relative_to(project).as_posix()
                for match in PLACEHOLDER.finditer(file.values.get(key, "")):
                    name = match.group(1).strip()
                    found.setdefault(name, {}).setdefault(env, (key, relative, file.keys[key]))
                    if name not in seen:
                        seen.add(name)
                        queue.append(name)
    return found


def check_sources(
    project: Path,
    sources: list[Source],
    refs: list[tuple[str, str, int]],
    keys: list[tuple[str, str]],
    globals_: set[str] | None = None,
    read_kinds: dict[str, set[str]] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    dynamic = dynamic_ports(project)
    environments = sorted({env for source in sources if not source.static for env in source.files})
    plain_paths = {f.path for s in sources if not s.secure for f in s.files.values()}
    for source in sources:
        if source.encrypted:
            for prop in source.files.values():
                prop.partial = True  # its keys are not known
            continue
        for env, prop in sorted(source.files.items()):
            read, problems = _read_file(prop.path, project)
            source.files[env] = read
            findings += problems
            if not source.secure and prop.path.is_relative_to(project / "src" / "main" / "resources"):
                findings += _plain_secrets(read, prop.path.relative_to(project).as_posix())
            if source.secure and prop.path not in plain_paths:  # else its plain values are read without secure::
                relative = prop.path.relative_to(project).as_posix()
                for key, value in read.values.items():
                    if not (value.startswith("![") and value.endswith("]")):
                        findings.append(
                            Finding(
                                "warning",
                                "secure-plain",
                                f"'{key}' is not encrypted. A secure properties file holds values as ![...] "
                                "encrypted with the environment's key.",
                                relative,
                                read.keys[key],
                            )
                        )
                    # A backslash is an escape that the file format decodes before Mule reads the value, and the
                    # decoder maps non-ASCII bytes to ASCII ones: skip both rather than emulate the decoder.
                    elif (
                        "\\" not in value
                        and value[2:-1].split("=", 1)[0].isascii()
                        and NOT_BASE64.search(value[2:-1].split("=", 1)[0])
                    ):
                        whose = "the environment's key" if env == "*" else f"the {env} key"
                        findings.append(
                            Finding(
                                "warning",
                                "secure-placeholder",
                                f"'{key}' holds ![...] text with characters that Mule's Base64 decoder rejects, "
                                "so it is not an encrypted value. It must be replaced with the real value encrypted "
                                f"with {whose}. Report it as a value to supply; do not put an example or made-up "
                                "value in its place.",
                                relative,
                                read.keys[key],
                            )
                        )
    plain = {key for s in sources if not s.secure for f in s.files.values() for key in f.keys} | (globals_ or set())
    plain_partial = any(f.partial for s in sources if not s.secure for f in s.files.values())
    secure_partial = any(f.partial for s in sources if s.secure for f in s.files.values())
    for name, config in keys:
        plain_files = (f for s in sources if not s.secure for f in s.files.values() if name in f.keys)
        test_only = project / "src" / "test"  # a file there is not in the packaged application
        holder = next((f for f in plain_files if not f.path.is_relative_to(test_only)), None)
        if holder is not None:
            findings.append(
                Finding(
                    "error",
                    "secure-key",
                    f"The encryption key property '{name}' is set in "
                    f"{holder.path.relative_to(project).as_posix()}, so the key is stored in the application. "
                    "Remove it: the platform passes the key.",
                    config,
                )
            )
    secure = {key for s in sources if s.secure for f in s.files.values() for key in f.keys}
    used: set[tuple[bool, str]] = set()
    reported: set[tuple[str, str]] = set()
    needs = _value_reads(project, sources, environments, {key for key, _, _ in refs})
    by_value = [(key, file, line) for key, reads in needs.items() for _, file, line in reads.values()]
    encrypted = {
        key: f.path.relative_to(project).as_posix()
        for s in sources
        if not s.secure
        for f in s.files.values()
        for key, value in f.values.items()
        if value.startswith("![") and value.endswith("]")
    }
    for index, (key, file, line) in enumerate([*refs, *by_value]):
        prefix, separator, rest = key.partition("::")
        if index < len(refs):
            used.add((prefix == "secure", rest) if separator else (False, key))
        if separator and prefix == "secure":
            analysed = any(s.secure and s.files for s in sources) and not secure_partial
            if analysed and rest not in secure and (rest, "missing") not in reported:
                reported.add((rest, "missing"))
                findings.append(
                    Finding(
                        "error",
                        "secure-missing",
                        f"'secure::{rest}' is read, but no secure properties file holds '{rest}'.",
                        file,
                        line,
                    )
                )
        elif not separator:
            if key in encrypted and (key, "prefix") not in reported:
                reported.add((key, "prefix"))
                findings.append(
                    Finding(
                        "error",
                        "secure-prefix",
                        f"'{key}' is encrypted in {encrypted[key]}, but it is read without secure::, which gives the "
                        f"text ![...] as it stands in the file (measured on Mule 4.9.22). Read 'secure::{key}', and "
                        "load the file with secure-properties:config.",
                        file,
                        line,
                    )
                )
            elif key in secure and key not in plain and not plain_partial and (key, "prefix") not in reported:
                reported.add((key, "prefix"))
                how = (
                    "the application then does not start"
                    if "placeholder" in (read_kinds or {}).get(key, {"placeholder"})
                    else "p() then returns null without an error"
                )
                findings.append(
                    Finding(
                        "error",
                        "secure-prefix",
                        f"'{key}' is only in a secure properties file, so it must be read as 'secure::{key}'; "
                        f"without the prefix {how}.",
                        file,
                        line,
                    )
                )
    key_names = {name for name, _ in keys}  # the platform passes the encryption key, so no file has to hold it
    everywhere = {(s.secure, key) for s in sources if s.static for f in s.files.values() for key in f.keys}
    everywhere |= {(False, name) for name in globals_ or set()}  # a global-property is a default everywhere
    for source in [s for s in sources if not s.static]:
        if not source.encrypted and any(f.partial for f in source.files.values()):
            continue  # anchors or aliases: the keys per environment are not known
        for env in environments:
            if env not in source.files:
                findings.append(
                    Finding(
                        "warning",
                        "env-parity",
                        f"Environment '{env}' has no file for '{source.pattern}' ({source.config}), so its "
                        "properties are missing there.",
                        source.config,
                    )
                )
        rows = []  # (key, how it is read, environments that lack it)
        checked = 0  # keys of this source that the configuration reads and the check compares
        for key in sorted({k for f in source.files.values() for k in f.keys}):
            name = f"secure::{key}" if source.secure else key
            direct = (source.secure, key) in used
            if not (direct or name in needs) or (source.secure, key) in everywhere:
                continue
            if not source.secure and (key in dynamic or key in key_names):
                continue
            kinds = (read_kinds or {}).get(name, {"placeholder"})
            missing = [env for env in environments if env in source.files and key not in source.files[env].keys]
            for env in [
                env for env in missing if env in needs.get(name, {}) and (not direct or kinds == {"p-default"})
            ]:
                reader, file, line = needs[name][env]
                findings.append(
                    Finding(
                        "warning",
                        "env-parity",
                        f"The value of '{reader}' for {env} reads '{name}', which is set for another environment and "
                        f"missing for {env}. Unless the platform sets it there (for example as a Runtime Manager "
                        f"property), ${{{reader}}} stops the start there, and p('{reader}') returns null without an "
                        "error (measured on Mule 4.9.22).",
                        file,
                        line,
                    )
                )
            if not direct or kinds == {"p-default"}:
                continue  # every read is p('key') default ...: the default applies where the key is missing
            checked += 1
            if missing:
                rows.append((key, kinds, missing))
        summarized = set()  # environments whose file lacks most keys: one finding lists them
        for env in environments:
            lacking = [(key, kinds) for key, kinds, missing in rows if env in missing]
            if len(lacking) < SUMMARY_MIN or 2 * len(lacking) < checked:
                continue
            summarized.add(env)
            names = ", ".join(f"'{key}'" for key, _ in lacking[:10])
            more = f" and {len(lacking) - 10} more" if len(lacking) > 10 else ""
            effect = (
                "the application does not start in that environment"
                if any("placeholder" in kinds for _, kinds in lacking)
                else "p() returns null for them there without an error"
            )
            findings.append(
                Finding(
                    "warning",
                    "env-parity",
                    f"The {env} file lacks {len(lacking)} of the {checked} keys that the configuration reads from "
                    f"'{source.pattern}': {names}{more}. Unless the platform sets them there (for example as "
                    f"Runtime Manager properties), {effect}.",
                    source.files[env].path.relative_to(project).as_posix(),
                )
            )
        for key, kinds, missing in rows:
            missing = [env for env in missing if env not in summarized]
            if not missing:
                continue
            have = next(f for f in source.files.values() if key in f.keys)
            effect = (
                "the application does not start in that environment"
                if "placeholder" in kinds
                else f"p('{'secure::' if source.secure else ''}{key}') returns null there without an error"
            )
            findings.append(
                Finding(
                    "warning",
                    "env-parity",
                    f"'{key}' is read by the configuration but missing for {', '.join(missing)}. Unless the "
                    f"platform sets it there (for example as a Runtime Manager property), {effect}.",
                    have.path.relative_to(project).as_posix(),
                    have.keys[key],
                )
            )
    return findings


def _external_imports(project: Path, configs: list[tuple[Path, ET.Element]]) -> bool:
    """True when a configuration file imports a file that is not in the project, such as one from a library."""
    folders = (project / "src" / "main" / "resources", project / "src" / "main" / "mule")
    return any(
        not name or "${" in name or local_file(project, folders, name) is None
        for _, root in configs
        for name in (e.get("file", "") for e in root.iter(CORE + "import"))
    )


def _count_properties(count: int) -> str:
    return "1 property" if count == 1 else f"{count} properties"


def check_no_property_files(
    project: Path, configs: list[tuple[Path, ET.Element]], sources: list[Source], refs: list[tuple[str, str, int]]
) -> list[Finding]:
    """The configuration reads properties but loads no property file itself, so nothing was checked: say so,
    instead of a clean result that looks like a passed check."""
    loads = (CORE + "configuration-properties", SECURE + "config")
    if sources or any(next(root.iter(tag), None) is not None for _, root in configs for tag in loads):
        return []  # a property file is loaded, even one whose name this check cannot resolve
    # Keys that need no property file: global-property, MUnit's dynamic ports, Mule's built-in properties, and
    # the environment property. A key of another properties provider, such as vault::name, needs none either.
    defined = (
        global_properties(configs) | dynamic_ports(project) | BUILT_IN_PROPERTIES | {environment_property(configs)}
    )
    read = [
        (key, file, line)
        for key, file, line in refs
        if (key.startswith("secure::") or "::" not in key) and key not in defined
    ]
    if not read:
        return []
    key, file, line = read[0]
    where = (
        "an imported file that is not in the project, such as one from a library, or the deployment"
        if _external_imports(project, configs)
        else "the deployment"
    )
    return [
        Finding(
            "warning",
            "property-files",
            f"The configuration reads {_count_properties(len({k for k, _, _ in read}))}, such as '{key}', but no "
            "file in src/main/mule loads a property file (configuration-properties or secure-properties:config), so no "
            f"property file was checked. The properties can come from {where}.",
            file,
            line,
        )
    ]


@dataclass
class ProjectSettings:
    """The places of the project that set a property, read once for the secret manager checks."""

    settings: list[tuple[str, str, str]]  # (name, value, file) of every global-property and plain property value
    global_names: set[str]
    plain_keys: set[str]
    plain_files: list[PropertyFile]


def _project_settings(project: Path, configs: list[tuple[Path, ET.Element]], sources: list[Source]) -> ProjectSettings:
    settings = [
        (e.get("name", ""), e.get("value", ""), path.relative_to(project).as_posix())
        for path, root in configs
        for e in root.iter(CORE + "global-property")
    ]
    global_names = {name for name, _, _ in settings}
    plain_files = [f for s in sources if not s.secure for f in s.files.values()]
    settings += [
        (name, value, f.path.relative_to(project).as_posix()) for f in plain_files for name, value in f.values.items()
    ]
    return ProjectSettings(settings, global_names, {k for f in plain_files for k in f.keys}, plain_files)


def _provider_reads(
    prefix: str, project: Path, refs: list[tuple[str, str, int]], plain_files: list[PropertyFile]
) -> list[tuple[str, str, int]]:
    """Reads of a properties provider (prefix::...) in the XML and DataWeave files and in plain property values."""
    reads = [(key, file, line) for key, file, line in refs if key.startswith(prefix + "::")]
    for prop in plain_files:
        relative = prop.path.relative_to(project).as_posix()
        for name, value in prop.values.items():
            reads.extend(
                (m.group(1).strip(), relative, prop.keys.get(name, 1))
                for m in PLACEHOLDER.finditer(value)
                if m.group(1).strip().startswith(prefix + "::")
            )
    return reads


def _check_provider_attribute(
    rule: str, attribute: str, value: str, file: str, *, secret: bool, hint: str, project: ProjectSettings
) -> Finding | None:
    """A provider attribute: a secret kept in the project (error), or a value only a property file sets (warning)."""
    value = value.strip()
    if not value:
        return None  # empty means "not set"
    if secret and not PLACEHOLDER.search(value):
        return Finding("error", f"{rule}-credentials", f"{attribute} is written in the configuration. {hint}", file)
    placeholder = PLACEHOLDER.fullmatch(value)
    if not placeholder:
        return None
    name = placeholder.group(1).strip()
    stored = sorted(
        {where for key, text, where in project.settings if key == name and text.strip() and "${" not in text}
    )
    if secret and stored:
        return Finding(
            "error",
            f"{rule}-credentials",
            f"{attribute} reads '{name}', which {', '.join(stored)} of the project sets, so the secret is stored in "
            f"the application. {hint}",
            file,
        )
    if name in project.plain_keys and name not in project.global_names:
        where = "a system property" if secret else "a system property or a global-property"
        return Finding(
            "warning",
            f"{rule}-attribute-property",
            f"{attribute} reads '{name}', which only a property file defines. The provider cannot read property "
            "files: unless the platform sets it as a system property, the application does not start "
            f'("Couldn\'t find configuration property value"). Use {where}.',
            file,
        )
    return None


def _dependency_version(project: Path, artifact: str) -> str | None:
    """The version of a dependency in pom.xml, with a ${property} of the same pom resolved."""
    root = _parse(project / "pom.xml")
    if root is None:
        return None
    found = root.findall(f"{POM}dependencies/{POM}dependency")
    value = next(
        ((d.findtext(POM + "version") or "").strip() for d in found if d.findtext(POM + "artifactId") == artifact), ""
    )
    placeholder = re.fullmatch(r"\$\{([^}]+)\}", value)
    if placeholder:
        value = (root.findtext(f"{POM}properties/{POM}{placeholder.group(1)}") or "").strip()
    return value if version_numbers(value) else None


def check_key_vault(
    project: Path,
    configs: list[tuple[Path, ET.Element]],
    refs: list[tuple[str, str, int]],
    settings: ProjectSettings,
) -> list[Finding]:
    """Azure Key Vault properties provider: configuration names, the read forms, and secrets kept in the project."""
    providers = [(path.relative_to(project).as_posix(), e) for path, root in configs for e in root.iter(AKV + "config")]
    reads = _provider_reads(AKV_PREFIX, project, refs, settings.plain_files)
    if not providers and not reads:
        return []
    findings: list[Finding] = []
    names = {e.get("name", "") for _, e in providers}
    for file, element in providers:
        name = element.get("name", "")
        if name.lower() in AKV_ASSETS or "::" in name:
            findings.append(
                Finding(
                    "error",
                    "akv-config-name",
                    f"The provider configuration name '{name}' is reserved or contains '::'; the application does "
                    "not start. Choose another name.",
                    file,
                )
            )
    external = _external_imports(project, configs)
    if reads and not providers:
        file, line = reads[0][1], reads[0][2]
        findings.append(
            Finding(
                "warning",
                "akv-config-missing",
                "Azure Key Vault values are read, but no azure-key-vault-properties-provider:config is in the "
                "project's files. Unless a library or domain defines it, the application does not start.",
                file,
                line,
            )
        )
    reported: set[str] = set()
    certificates: set[str] = set()
    for key, file, line in reads:
        parts = key.split("::")
        # prefix::asset::name, or prefix::configuration::asset::name; a secret can itself be named "certificate".
        asset = next((part.lower() for part in parts[1:3] if part.lower() in AKV_ASSETS), "")
        if len(parts) >= 3 and asset == "certificate" and key not in certificates:
            certificates.add(key)
            provider = _dependency_version(project, AKV_ARTIFACT)
            newer = provider is not None and (version_numbers(provider) or ()) > AKV_CERTIFICATE_EMPTY
            findings.append(
                Finding(
                    "warning" if newer else "error",
                    "akv-certificate",
                    f"'{key}' reads a certificate, but provider 2.2.4 gives an empty text for it, without an error and "
                    "without a call to the vault (measured). "
                    + (f"Version {provider} was not measured: check the value in a test. " if newer else "")
                    + "Store the value as a secret and read it with ::secret::.",
                    file,
                    line,
                )
            )
        if len(parts) >= 3 and parts[1].lower() in AKV_ASSETS:
            if len(names) > 1 and key not in reported:
                reported.add(key)
                findings.append(
                    Finding(
                        "error",
                        "akv-legacy",
                        f"'{key}' does not name a configuration, but the application has {len(names)} provider "
                        "configurations; the provider rejects the read. Write "
                        f"'{AKV_PREFIX}::<config-name>::{'::'.join(parts[1:])}'.",
                        file,
                        line,
                    )
                )
        elif (
            len(parts) >= 4
            and parts[2].lower() in AKV_ASSETS
            and parts[1] not in names
            and not external
            and providers
            and key not in reported
        ):
            reported.add(key)
            findings.append(
                Finding(
                    "error",
                    "akv-config-unknown",
                    f"'{key}' names the provider configuration '{parts[1]}', which the application does not "
                    f"define (defined: {', '.join(sorted(names))}).",
                    file,
                    line,
                )
            )
    hint = (
        "Leave clientSecret out and let the platform pass AZURE_CLIENT_SECRET, or read it from a property that the "
        "platform sets."
    )
    for file, element in providers:
        for attribute in ("keyVaultName", "tenantId", "clientId", "clientSecret", "uriOverride"):
            finding = _check_provider_attribute(
                "akv",
                attribute,
                element.get(attribute) or "",
                file,
                secret=attribute == "clientSecret",
                hint=hint,
                project=settings,
            )
            if finding:
                findings.append(finding)
    return findings


def _hcv_key_problem(key: str) -> str | None:
    """Why a ${hashicorp::path#field} read is malformed, following the provider's own parser; None when it is valid."""
    rest = key[len(HCV_PREFIX) + 2 :]
    if rest.count("#") != 1:
        return "it must contain exactly one '#' between the path and the field"
    path, field = rest.split("#")
    if not path or not field:
        return "the path and the field must not be empty"
    if any(segment in ("", ".", "..") for segment in path.split("/")):
        return "the path must not start or end with '/', or contain '//', '.' or '..' segments"
    if field.startswith("/") and re.search(r"~(?![01])", field):
        return "in a JSON Pointer field, '~' must be followed by 0 or 1"
    return None


def check_hashicorp_vault(
    project: Path,
    configs: list[tuple[Path, ET.Element]],
    refs: list[tuple[str, str, int]],
    settings: ProjectSettings,
) -> list[Finding]:
    """HashiCorp Vault properties provider: one configuration, the read form, and secrets kept in the project."""
    providers = [(path.relative_to(project).as_posix(), e) for path, root in configs for e in root.iter(HCV + "config")]
    reads = _provider_reads(HCV_PREFIX, project, refs, settings.plain_files)
    if not providers and not reads:
        return []
    findings: list[Finding] = []
    if len(providers) > 1:
        findings.append(
            Finding(
                "error",
                "hcv-config-count",
                f"The application has {len(providers)} HashiCorp Vault provider configurations. Every "
                "${hashicorp::...} read goes to the first one that Mule loads, and the others are never used. Keep "
                "one.",
                providers[1][0],
            )
        )
    if reads and not providers:
        findings.append(
            Finding(
                "warning",
                "hcv-config-missing",
                "HashiCorp Vault values are read, but no hashicorp-vault-properties:config is in the project's "
                "files. Unless a library or domain defines it, the application does not start.",
                reads[0][1],
                reads[0][2],
            )
        )
    reported: set[str] = set()
    for key, file, line in reads:
        problem = _hcv_key_problem(key)
        if problem and key not in reported:
            reported.add(key)
            findings.append(
                Finding(
                    "error",
                    "hcv-key",
                    f"'{key}' is not a valid read: {problem}. The provider stops the start. Write "
                    "hashicorp::path#field.",
                    file,
                    line,
                )
            )
    hint = (
        'Read it from a property that the platform sets, such as token="${vault.token}", and keep its value out of '
        "the project."
    )
    for file, config in providers:
        for element in config.iter():
            for attribute, value in element.attrib.items():
                if "${" + HCV_PREFIX + "::" in value:
                    findings.append(
                        Finding(
                            "error",
                            "hcv-self-read",
                            f"{attribute} of the provider configuration reads HashiCorp Vault itself. The provider's "
                            "own settings must come from system properties or the deployment.",
                            file,
                        )
                    )
                    continue
                if element is not config and element.tag not in HCV_AUTHENTICATION:
                    continue  # TLS and proxy settings: not measured
                if element is config and attribute not in HCV_CONFIG_ATTRIBUTES:
                    continue
                finding = _check_provider_attribute(
                    "hcv",
                    attribute,
                    value,
                    file,
                    secret=attribute in HCV_SECRETS,
                    hint=hint,
                    project=settings,
                )
                if finding:
                    findings.append(finding)
    return findings


def check_aws_secrets_manager(
    project: Path,
    configs: list[tuple[Path, ET.Element]],
    refs: list[tuple[str, str, int]],
    settings: ProjectSettings,
) -> list[Finding]:
    """AWS Secrets Manager properties provider: one configuration, the read form, and keys kept in the project."""
    providers = [(path.relative_to(project).as_posix(), e) for path, root in configs for e in root.iter(ASM + "config")]
    reads = _provider_reads(ASM_PREFIX, project, refs, settings.plain_files)
    if not providers and not reads:
        return []
    findings: list[Finding] = []
    if len(providers) > 1:
        findings.append(
            Finding(
                "error",
                "asm-config-count",
                f"The application has {len(providers)} AWS Secrets Manager provider configurations. Every "
                "${aws-secrets::...} read goes to the first one that Mule loads, and the others are never used. Keep "
                "one.",
                providers[1][0],
            )
        )
    if reads and not providers:
        findings.append(
            Finding(
                "warning",
                "asm-config-missing",
                "AWS Secrets Manager values are read, but no aws-secrets-manager-properties-override:config is in "
                "the project's files. Unless a library or domain defines it, the application does not start.",
                reads[0][1],
                reads[0][2],
            )
        )
    reported: set[str] = set()
    for key, file, line in reads:
        name, separator, rest = key[len(ASM_PREFIX) + 2 :].partition("::")
        if key in reported or (name and not separator):
            continue
        reported.add(key)
        if not name:
            findings.append(
                Finding(
                    "error",
                    "asm-key",
                    f"'{key}' has no secret name. Write aws-secrets::<secret-name>.",
                    file,
                    line,
                )
            )
        else:
            findings.append(
                Finding(
                    "warning",
                    "asm-key-extra",
                    f"'{key}' reads the secret '{name}': the provider ignores '::{rest}'. AWS secret names never "
                    "contain '::'. Write aws-secrets::<secret-name>, and read a JSON field with "
                    "#[read(p('<key>'), 'application/json').field].",
                    file,
                    line,
                )
            )
    hint = (
        "Leave the access keys out and let the AWS default credential chain find them (for example the "
        "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY that the platform sets), or read them from properties that the "
        "platform sets."
    )
    for file, config in providers:
        for element in config.iter():
            for attribute, value in element.attrib.items():
                if "${" + ASM_PREFIX + "::" in value:
                    findings.append(
                        Finding(
                            "error",
                            "asm-self-read",
                            f"{attribute} of the provider configuration reads AWS Secrets Manager itself. The "
                            "provider's own settings must come from system properties or the deployment.",
                            file,
                        )
                    )
                    continue
                if attribute not in ASM_ATTRIBUTES.get(element.tag, ()):
                    continue
                finding = _check_provider_attribute(
                    "asm",
                    attribute,
                    value,
                    file,
                    secret=attribute in ASM_SECRETS,
                    hint=hint,
                    project=settings,
                )
                if finding:
                    findings.append(finding)
    return findings


def _first_line(path: Path, pattern: str) -> int | None:
    """The number of the first line that matches pattern, or None."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return next((number for number, text in enumerate(lines, 1) if re.search(pattern, text)), None)


def _element_lines(path: Path, root: ET.Element) -> dict[ET.Element, int]:
    """The line of each element of a parsed file: ElementTree does not keep it."""
    lines: list[int] = []
    parser = xml.parsers.expat.ParserCreate()
    parser.StartElementHandler = lambda _name, _attributes: lines.append(parser.CurrentLineNumber)
    with contextlib.suppress(*XML_ERRORS):
        parser.Parse(path.read_bytes(), True)
    return dict(zip(root.iter(), lines))


def _value_in(text: str, files: list[PropertyFile], depth: int = 0) -> tuple[str, PropertyFile | None, int] | None:
    """The text with the values that the files give to its ${...}, and the place of the last value. None when a value is
    not known: two files set the key, no file does, or it is secure::."""
    place: tuple[PropertyFile | None, int] = (None, 0)
    for match in PLACEHOLDER.finditer(text):
        key = match.group(1).strip()
        holders = [file for file in files if key in file.values]
        if len(holders) != 1 or depth > 5 or any(file.partial for file in files):
            return None
        inner = _value_in(holders[0].values[key], files, depth + 1)
        if inner is None:
            return None
        text = text.replace(match.group(0), inner[0])
        place = (inner[1], inner[2]) if inner[1] else (holders[0], holders[0].keys[key])
    return text, *place


def _settled(
    written: str, project: Path, sources: list[Source], globals_: set[str]
) -> dict[tuple[str, str | None, int | None], list[str]]:
    """{(value, property file and line that hold it, or None): environments ("*" without any)} for a text with ${...}.
    An environment whose value is not known is left out. The files must be read."""
    if any(match.group(1).strip() in globals_ for match in PLACEHOLDER.finditer(written)):
        return {}  # a global-property and a file: which one wins is not judged here
    main = project / "src" / "main" / "resources"  # a file for the tests is not in the packaged application
    found: dict[tuple[str, str | None, int | None], list[str]] = {}
    for env in sorted({env for s in sources if not s.static for env in s.files}) or ["*"]:
        files = [f for s in sources for name, f in s.files.items() if name in (env, "*") and not s.secure]
        value = _value_in(written, files)
        if value is None or (value[1] and not value[1].path.is_relative_to(main)):
            continue
        place = (value[1].path.relative_to(project).as_posix(), value[2]) if value[1] else (None, None)
        found.setdefault((value[0].strip(), *place), []).append(env)
    return found


def _server_url(element: ET.Element) -> str:
    """The JDBC URL of a Database connection without any login, as far as its server; "" for any other element."""
    attributes = {name.lower() for name in element.attrib}
    if attributes & {"user", "password", "connectionproperties", "tlscontext"}:
        return ""
    if any(
        "connection-properties" in str(child.tag) or str(child.tag).endswith("}context") for child in element.iter()
    ):
        return ""
    if element.tag == DB + "generic-connection":
        return element.get("url", "")
    start, host = TYPED_URLS.get(str(element.tag)), element.get("host")
    return start + host if start and host else ""


def check_connections(
    project: Path, configs: list[tuple[Path, ET.Element]], sources: list[Source], globals_: set[str]
) -> list[Finding]:
    """Settings of a connection that are right in one environment and wrong in another. The files must be read."""
    findings: list[Finding] = []
    urls = {e.get("config-ref") for _, root in configs for e in root.iter(HTTP + "request") if e.get("url")}
    connections: list[tuple[str, str, str, int | None]] = []  # (rule, value as written, file, line)
    for path, root in configs:
        lines = _element_lines(path, root)
        relative = path.relative_to(project).as_posix()
        for element in root.iter():
            if element.tag.startswith(DB):
                values = (("memory-database", element.get("url", "")), ("database-login", _server_url(element)))
                connections += [(rule, value, relative, lines.get(element)) for rule, value in values if value]
        connections += [
            ("plain-http-port", element.get("port", ""), relative, lines.get(element))
            for config in root.iter(HTTP + "request-config")
            if config.get("name") not in urls  # an operation with its own url takes the protocol from there
            for element in config.iter(HTTP + "request-connection")
            if element.get("protocol") is None and element.get("port")
        ]
    for rule, written, relative, line in connections:
        for (value, holder, at), known in _settled(written, project, sources, globals_).items():
            file, at = (holder, at) if holder else (relative, line)
            envs = known if rule == "plain-http-port" else [env for env in known if LASTING_ENVIRONMENT.search(env)]
            where = "" if envs == ["*"] else f" for {', '.join(envs)}"
            if not envs:
                continue
            if rule == "memory-database" and MEMORY_URL.match(value):
                message = (
                    f"A Database connection uses a database in the memory of the runtime{where}: its data is gone "
                    "after a restart, and each replica has its own. Set the URL of the real database, or ask for it."
                )
                findings.append(Finding("warning", "memory-database", message, file, at))
            elif rule == "database-login" and SERVER_URL.match(value) and not LOGIN_WORD.search(value):
                message = (
                    f"The Database connection in {relative}, line {line}, has no user and no password{where}, and its "
                    "URL has none either. Unless the server lets this machine in without them, add them, from "
                    "properties that the platform or a secure file sets."
                )
                findings.append(Finding("warning", "database-login", message, file, at))
            elif rule == "plain-http-port" and value == "443":
                message = (
                    f"An http:request-connection ({relative}, line {line}) has port 443{where} but no protocol, and "
                    'the default is HTTP, so the request goes to an HTTPS port without TLS. Write protocol="HTTPS", '
                    "or read it from a property when another environment uses HTTP."
                )
                findings.append(Finding("warning", "plain-http-port", message, file, at))
    return findings


def check_global_property_secrets(project: Path, configs: list[tuple[Path, ET.Element]]) -> list[Finding]:
    """A global-property named like a secret whose literal value looks generated: stored in the application."""
    findings = []
    for path, root in configs:
        lines = _element_lines(path, root)
        for element in root.iter(CORE + "global-property"):
            name = element.get("name", "")
            if not (_secret_name(name) and _looks_generated(element.get("value", ""))):
                continue
            findings.append(
                Finding(
                    "warning",
                    "plain-secret",
                    f"global-property '{name}' looks like a secret written in plain text, so it is stored in the "
                    "application and in its repository, even when the deployment sets another value. Remove the "
                    "value and let the platform or a secrets manager supply it, and change the secret if the "
                    "repository was shared.",
                    path.relative_to(project).as_posix(),
                    lines.get(element),
                )
            )
    return findings


def check_runtime(project: Path) -> list[Finding]:
    """A Mule version in pom.xml or a parent that is older than the ones this skill was measured on."""
    old = {
        name: value
        for name, value in runtime_versions(project).items()
        if (version_numbers(value) or OLDEST_MULE) < OLDEST_MULE
    }
    if not old:
        return []
    named = " and ".join(f"Mule {value} ({RUNTIME_PLACES[name]})" for name, value in sorted(old.items()))
    return [
        Finding(
            "warning",
            "old-runtime",
            f"pom.xml or a parent sets {named}. These skills are made for Mule 4.9 LTS and later on Java 17: their "
            "rules and examples were measured there, and an older version can behave differently. Say so in your "
            "answer. Do not change the Mule version unless the user asks for it.",
            "pom.xml",
        )
    ]


def check_deployment_java(project: Path) -> list[Finding]:
    """A CloudHub 2.0 deployment of a Mule version for Java 17 that does not name the Java version."""
    chain, missing = pom_walk(project / "pom.xml", local_repository(project))
    sections = [
        (section, element is chain[0])
        for element in chain
        for section in element.iter()
        if isinstance(section.tag, str) and section.tag.rpartition("}")[2] == "cloudhub2Deployment"
    ]
    names = {item.tag.rpartition("}")[2] for section, _ in sections for item in section if isinstance(item.tag, str)}
    if missing or not any(own for _, own in sections) or "javaVersion" in names:
        return []  # a parent that cannot be read, or one that only offers the section, decides
    written = " ".join(section.findtext(f"{section.tag[:-19]}muleVersion") or "" for section, _ in sections)
    deployed = runtime_versions(project, "cloudhub2Deployment").get("muleVersion", "")
    version = version_numbers(deployed)
    if "java" in (written + deployed).lower() or version is None or version < OLDEST_MULE:
        return []  # a version such as 4.9.22:5e-java17 names it
    return [
        Finding(
            "warning",
            "deployment-java",
            f"cloudhub2Deployment deploys Mule {deployed}, which runs on Java 17, without <javaVersion>. The MuleSoft "
            "documentation of the mule-maven-plugin gives Java 8 as its default, and EDGE as the default of "
            "<releaseChannel> (not measured here). Write both, such as <javaVersion>17</javaVersion> and "
            "<releaseChannel>LTS</releaseChannel>.",
            "pom.xml",
            _first_line(project / "pom.xml", r"<cloudhub2Deployment\b"),
        )
    ]


def check_team_file(project: Path) -> list[Finding]:
    """A team file that cannot be read: none of its settings counts, so the checks below would say nothing."""
    problem = conventions.team_file_problem(project)
    if problem:
        return [Finding("warning", "conventions-invalid", *problem)]
    return [
        Finding("warning", "conventions-ignored", f"A part of the team's conventions has no effect: {warning}.", None)
        for warning in conventions.effective(project)["warnings"]
    ]


def check_deployment_target(project: Path) -> list[Finding]:
    """A deployment section of the mule-maven-plugin for another target than the team's deployment.target."""
    try:
        result = conventions.effective(project)
    except conventions.ConventionsError:
        return []  # check_team_file reports it
    if "deployment.target" not in result["team_keys"]:
        return []
    chosen = result["conventions"]["deployment"]["target"]
    findings = []
    for target, pom in dict.fromkeys(conventions.deployment_targets(project)):  # profiles can repeat a section
        if target != chosen:
            section = next(name for name, value in conventions.DEPLOYMENT_SECTIONS.items() if value == target)
            findings.append(
                Finding(
                    "warning",
                    "deployment-target",
                    f"{pom} deploys to {target} ({section}), but the team's mule-conventions.yaml sets "
                    f"deployment.target to {chosen}. Check which one is right: the platform decides, for example, "
                    "whether schedules run on every replica and where secrets go.",
                    pom,
                    _first_line(project / pom, rf"<{section}\b"),
                )
            )
    return findings


def check_deployment_secrets(project: Path) -> list[Finding]:
    """A secret passed in the plain properties of a CloudHub 2.0 or Runtime Fabric deployment section."""
    findings = []
    for pom in conventions.project_poms(project):
        try:
            root = ET.parse(pom).getroot()  # noqa: S314  # a POM of the project, read only
        except XML_ERRORS:
            continue
        lines = _element_lines(pom, root)
        for section in root.iter():
            name = section.tag.rpartition("}")[2]
            if name not in ENCRYPTING_DEPLOYMENTS:
                continue
            for holder in section:
                if holder.tag.rpartition("}")[2] != "properties":
                    continue
                for item in holder:
                    key = item.tag.rpartition("}")[2] if isinstance(item.tag, str) else ""
                    if not _secret_name(key) or (item.text or "").strip().lower() in ("true", "false"):
                        continue
                    findings.append(
                        Finding(
                            "warning",
                            "deploy-plain-secret",
                            f"'{key}' is a plain deployment property of {name}, so the platform stores it without "
                            "encryption. MuleSoft documentation: <secureProperties> instruct CloudHub 2.0 and Runtime "
                            "Fabric to encrypt the values before they store them. Move it to <secureProperties> of "
                            "the same section.",
                            pom.relative_to(project).as_posix(),
                            lines.get(item),
                        )
                    )
    return findings


def check_secrets_provider(project: Path, configs: list[tuple[Path, ET.Element]]) -> list[Finding]:
    """The source of secrets that the team file names, against the sources that the project configures."""
    team_file = conventions.find_team_file(project)
    if team_file is None:
        return []
    in_project = (project / conventions.TEAM_FILE).is_file()
    shown = conventions.TEAM_FILE if in_project else f"../{conventions.TEAM_FILE} (in the parent folder)"
    try:
        result = conventions.effective(project)
    except conventions.ConventionsError:
        return []  # check_team_file reports it
    if "configuration.secrets-provider" not in result["team_keys"]:
        return []  # the default gives way to the project's own pattern
    chosen = result["conventions"].get("configuration", {}).get("secrets-provider")
    if chosen not in SECRET_SOURCES or _external_imports(project, configs):
        return []  # "other", or a library may configure the chosen source
    used: dict[str, str] = {}
    for path, root in configs:
        for name, tag in SECRET_SOURCES.items():
            if next(root.iter(tag), None) is not None:
                used.setdefault(name, path.relative_to(project).as_posix())
    if not used or chosen in used:
        return []
    others = sorted(used)
    return [
        Finding(
            "warning",
            "secrets-provider",
            f"The team's {shown} names {chosen} as the source of secrets, but the project "
            f"configures {', '.join(others)} and not {chosen}. Use {chosen} for new secrets, or ask whether "
            "this project is an exception.",
            used[others[0]],
        )
    ]


def _holds(jars: list[Path], entries: list[str]) -> Path | None:
    """The first jar that holds one of the entries."""
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as archive:
                names = set(archive.namelist())
        except (OSError, zipfile.BadZipFile):
            continue
        if not names.isdisjoint(entries):
            return jar
    return None


def _coordinates(jar: Path, project: Path) -> tuple[str, str]:
    """groupId and artifactId of a jar in the local Maven repository."""
    parts = jar.parent.parent.relative_to(local_repository(project)).parts
    return ".".join(parts[:-1]), parts[-1]


def _namespace(root: ET.Element) -> str:
    """The namespace of a POM as ElementTree writes it: Maven also reads a POM without one."""
    return root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""


def _may_bring(listed: list[Path], entries: list[str], project: Path) -> bool:
    """Whether a dependency of the listed jars may hold one of the entries. Mule loads those too (measured), in the
    version that Maven chooses: here every local version counts, and an artifact that is not local may hold it."""
    repository = local_repository(project)
    queue = [jar.with_suffix(".pom") for jar in listed]
    seen: set[tuple[str, str]] = set()
    while queue:
        chain, missing = pom_walk(queue.pop(), repository)
        if missing or not chain:
            return True
        for root in chain:
            ns = _namespace(root)
            for dependency in root.findall(f"{ns}dependencies/{ns}dependency"):
                group, artifact, scope, optional = (
                    (dependency.findtext(ns + name) or "").strip()
                    for name in ("groupId", "artifactId", "scope", "optional")
                )
                if scope in ("test", "provided", "system") or optional == "true" or (group, artifact) in seen:
                    continue
                if "${" in group:  # such as ${project.groupId}
                    return True
                seen.add((group, artifact))
                folder = repository.joinpath(*group.split("."), artifact)
                jars = sorted(folder.glob(f"*/{artifact}-*.jar"))
                if not jars or _holds(jars, entries):
                    return True
                queue += [pom for jar in jars if (pom := jar.with_suffix(".pom")).is_file()]
    return False


def _other_jar(holder: Path | None, classes: tuple[str, ...], project: Path) -> tuple[str, str]:
    """The artifact that a driver needs beside the jar with its class, and a class in it."""
    if holder and _coordinates(holder, project) == ("org.apache.derby", "derbytools"):
        return next((SPLIT_DRIVERS[name] for name in classes if name in SPLIT_DRIVERS), ("", ""))
    return "", ""


def _shared_library(group: str, artifact: str) -> str:
    return f"<sharedLibrary><groupId>{group}</groupId><artifactId>{artifact}</artifactId></sharedLibrary>"


def check_drivers(
    project: Path, configs: list[tuple[Path, ET.Element]], sources: list[Source], globals_: set[str]
) -> list[Finding]:
    """A Database connection whose JDBC driver class is in no library that the application shares with the connector."""
    # (file, line, element, driver classes, environments whose property file names the class)
    wanted: list[tuple[str, int | None, str, tuple[str, ...], list[str]]] = []
    for path, root in configs:
        lines = _element_lines(path, root)
        for element in root.iter():
            name = str(element.tag)
            driver = (element.get("driverClassName") or "").strip() if name == DB + "generic-connection" else ""
            place, shown_name = (path.relative_to(project).as_posix(), lines.get(element)), name.removeprefix(DB)
            if name in DRIVERS or (driver and "${" not in driver and "#[" not in driver):
                wanted.append((*place, f"db:{shown_name}", DRIVERS.get(name) or (driver,), []))
            elif "${" in driver:
                shown_name = f"db:{shown_name} ({place[0]}, line {place[1]})"
                wanted += [
                    (file, at, shown_name, (value,), envs)
                    for (value, file, at), envs in _settled(driver, project, sources, globals_).items()
                    if file and value and "${" not in value and "#[" not in value
                ]
    chain, missing = pom_walk(project / "pom.xml", local_repository(project))
    if not wanted or missing or not chain:
        return []
    shared = set()
    for root in chain:
        ns = _namespace(root)
        # A domain can hold the driver, and additionalPluginDependencies gives a library to one connector.
        if next(root.iter(ns + "additionalPluginDependencies"), None) is not None:
            return []
        if any((classifier.text or "").strip() == "mule-domain" for classifier in root.iter(ns + "classifier")):
            return []
        for library in root.iter(ns + "sharedLibrary"):
            shared.add(tuple((library.findtext(ns + name) or "").strip() for name in ("groupId", "artifactId")))
    if any("${" in part for library in shared for part in library):
        return []
    every = dependency_jars(project)
    if shared - {_coordinates(jar, project) for jar in every}:
        return []  # a library that is not in the local repository, or comes through another dependency
    jars = dependency_jars(project, without=("test", "provided", "system"))  # Maven packages only these
    listed = [jar for jar in jars if _coordinates(jar, project) in shared]
    outside = [jar for jar in dependency_jars(project, without=("test",)) if jar not in jars]
    findings = []
    for file, line, connection, classes, envs in wanted:
        entries = [name.replace(".", "/") + ".class" for name in classes]
        names = " or ".join(classes)
        if envs and envs != ["*"]:
            names += f" for {', '.join(envs)}"
        shown = "a test that mocks the operation does not show it."
        found = _holds(listed, entries)
        if found or (listed and _may_bring(listed, entries, project)):
            other, entry = _other_jar(found, classes, project)
            if other and not _holds([*listed, *outside], [entry]) and not _may_bring(listed, [entry], project):
                step, error = "Add it as a <dependency>, and list", ""
                if _holds(jars, [entry]):
                    step, error = "List", ' with DB:CONNECTIVITY ("No suitable driver found")'
                elif _holds(every, [entry]):
                    step = "Its scope is test, so the packaged application lacks it. Remove that scope, and list"
                message = (
                    f"{connection} loads the driver class {names} from the listed derbytools, but the rest of this "
                    f"driver is in {other}, which is not listed. The application starts, and the first database "
                    f"operation fails{error}; {shown} {step} "
                    f"{_shared_library('org.apache.derby', other)} too, in the configuration of the mule-maven-plugin."
                )
                findings.append(Finding("error", "driver-library", message, file, line))
            continue
        if _holds(outside, entries):  # the POM says that the runtime gives it
            continue
        holder = _holds(jars, entries)
        unpackaged = None if holder else _holds(every, entries)
        if unpackaged and envs and not any(LASTING_ENVIRONMENT.search(env) for env in envs):
            continue  # a driver for tests, and an environment that can be for them
        holder = holder or unpackaged
        if holder is None:  # a library in several jars, such as the Derby client: look beside those of the project
            beside = {jar.parent.parent.parent for jar in listed or jars if not jar.stem.endswith("-mule-plugin")}
            holder = _holds([jar for folder in sorted(beside) for jar in sorted(folder.glob("*/*/*.jar"))], entries)
        where = (
            f"the listed libraries ({', '.join(sorted(a for _, a in shared))}) do not hold it"
            if shared
            else ("pom.xml lists no <sharedLibrary>")
        )
        if unpackaged:
            where = "its library has the scope test, so it is not in the packaged application"
        if holder:
            group, artifact = _coordinates(holder, project)
            step = "Add it as a <dependency>, and list"
            if holder in every:
                step = "Remove that scope from its <dependency>, and list" if unpackaged else "List"
            fix = (
                f"{artifact} holds it. {step} "
                f"{_shared_library(group, artifact)} in the configuration of the mule-maven-plugin."
            )
            other, entry = _other_jar(holder, classes, project)
            if (
                other
                and not _holds([*listed, *outside], [entry])
                and not (listed and _may_bring(listed, [entry], project))
            ):
                fix += f" This driver needs {other} in the same way: with derbytools alone, the operation still fails."
        else:
            fix = (
                "Add the library that holds the class as a <dependency>, and list it as a <sharedLibrary> in the "
                "configuration of the mule-maven-plugin."
            )
        findings.append(
            Finding(
                "error",
                "driver-library",
                f"{connection} loads the driver class {names}, but {where}. The application starts, and the first "
                f'database operation fails with DB:CONNECTIVITY ("Cannot load class"); {shown} {fix}',
                file,
                line,
            )
        )
    return findings


def _imported(project: Path, listed: set[str]) -> set[str]:
    """The files of src/main/mule that the listed ones import, also through one another: Mule loads them (measured on
    Mule 4.9.22)."""
    mule, resources = (project / "src" / "main" / name for name in ("mule", "resources"))
    found: set[Path] = set()
    queue = [mule / name for name in sorted(listed)]
    while queue:
        root = _parse(queue.pop())
        for element in root.iter(CORE + "import") if root is not None else []:
            name = element.get("file", "")
            file = None if not name or "${" in name else local_file(project, (resources, mule), name)
            if file is not None and file not in found:
                found.add(file)
                queue.append(file)
    return {file.relative_to(mule).as_posix() for file in found if file.is_relative_to(mule)}


def check_artifact(project: Path) -> list[Finding]:
    path = project / "mule-artifact.json"
    if not path.is_file():
        return [Finding("error", "artifact", "mule-artifact.json is missing.", "mule-artifact.json")]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as err:
        return [Finding("error", "artifact", f"mule-artifact.json is not valid JSON: {err}.", "mule-artifact.json")]
    if not isinstance(data, dict):
        return [Finding("error", "artifact", "mule-artifact.json is not a JSON object.", "mule-artifact.json")]
    findings = []
    java = data.get("javaSpecificationVersions")
    version = re.match(r"(\d+)\.(\d+)", str(data.get("minMuleVersion", "")))
    minor = (int(version.group(1)), int(version.group(2))) if version else (0, 0)
    javas = [str(v) for v in java] if isinstance(java, list) else []
    supported = LTS_JAVA.get(minor)
    if minor >= min(LTS_JAVA) and (
        not javas or any(not v.isdigit() or int(v) < OLDEST_JAVA or (supported and v not in supported) for v in javas)
    ):
        allowed = (
            f"Java {', '.join(supported)}"
            if supported
            else f"the Java versions of that runtime, {OLDEST_JAVA} or later"
        )
        findings.append(
            Finding(
                "warning",
                "artifact",
                f"With minMuleVersion {data['minMuleVersion']}, javaSpecificationVersions must list only {allowed}, "
                f'such as ["{OLDEST_JAVA}"]. mule-maven-plugin 4.10.3 and later fails the build when the field is '
                "missing or lists an unsupported version; older plugin versions do not check it.",
                "mule-artifact.json",
            )
        )
    runtime = runtime_versions(project).get("runtimeVersion")
    wanted = version_numbers(str(data.get("minMuleVersion", "")))
    available = version_numbers(runtime) if runtime else None
    if wanted and available and wanted > available:
        findings.append(
            Finding(
                "error",
                "artifact",
                f"minMuleVersion {data['minMuleVersion']} is higher than the runtime {runtime} that MUnit uses "
                "(pom.xml or a parent): the application does not start and MUnit runs no test. Use the runtime version "
                "or a lower one.",
                "mule-artifact.json",
            )
        )
    listed = data.get("configs")
    if isinstance(listed, list):
        mule = project / "src" / "main" / "mule"
        names = {p.relative_to(mule).as_posix() for p in mule.rglob("*.xml")} if mule.is_dir() else set()
        findings.extend(
            Finding(
                "error",
                "artifact",
                f"\"configs\" names '{name}', which is not in src/main/mule: the application does not start.",
                "mule-artifact.json",
            )
            for name in [str(n) for n in listed if str(n) not in names]
        )
        loaded = _imported(project, {str(n) for n in listed})
        findings.extend(
            Finding(
                "error",
                "artifact",
                f"\"configs\" leaves out '{name}', so Mule does not load it. Add it, or remove the list.",
                "mule-artifact.json",
            )
            for name in sorted(names - {str(n) for n in listed} - loaded)
        )
    return findings


# ---------------------------------------------------------------- start


def _munit_in_parents(project: Path) -> bool | None:
    """Whether a parent POM declares the munit-maven-plugin (in plugins or pluginManagement); None when a parent
    is neither next to the project nor in the local Maven repository."""
    chain, missing = pom_walk(project / "pom.xml", local_repository(project))
    for parent in chain[1:]:
        if any(plugin.findtext(POM + "artifactId") == "munit-maven-plugin" for plugin in parent.iter(POM + "plugin")):
            return True
    return None if missing else False


def _start_pom(pom: Path, properties: dict[str, str], project: Path | None = None) -> None:
    """Write the properties into the MUnit plugin's systemPropertyVariables of a copied pom. When only a parent
    POM declares the plugin, declare it in the copy too, so the properties reach it."""
    ET.register_namespace("", POM[1:-1])
    try:
        tree = ET.parse(pom)  # noqa: S314  # the project's own pom, in a throwaway copy
    except XML_ERRORS as err:
        raise UsageError(f"pom.xml cannot be read as XML: {err}") from err
    root = tree.getroot()
    if project is not None:
        keep_parent(root, project, pom)
    active = root.findall(f"{POM}build/{POM}plugins/{POM}plugin")  # not pluginManagement or profiles
    plugin = next((p for p in active if p.findtext(POM + "artifactId") == "munit-maven-plugin"), None)
    if plugin is None:
        inherited = _munit_in_parents(project) if project is not None else False
        if inherited is None:
            raise UsageError(
                "pom.xml has no munit-maven-plugin, and its parent POM is neither next to the project nor in the "
                "local Maven repository, so the application cannot be started with MUnit. Build or install the "
                "parent first."
            )
        if not inherited:
            raise UsageError("pom.xml has no munit-maven-plugin, so the application cannot be started with MUnit.")
        build = root.find(POM + "build")
        build = ET.SubElement(root, POM + "build") if build is None else build
        plugins = build.find(POM + "plugins")
        plugins = ET.SubElement(build, POM + "plugins") if plugins is None else plugins
        plugin = ET.SubElement(plugins, POM + "plugin")  # the version and executions come from the parent
        ET.SubElement(plugin, POM + "groupId").text = "com.mulesoft.munit.tools"
        ET.SubElement(plugin, POM + "artifactId").text = "munit-maven-plugin"
    configuration = plugin.find(POM + "configuration")
    if configuration is None:
        configuration = ET.SubElement(plugin, POM + "configuration")
    # An execution's own configuration wins over the plugin's, so both get the same changes.
    for config in [configuration, *plugin.findall(f"{POM}executions/{POM}execution/{POM}configuration")]:
        for name in ("coverage", "munitTest", "munitTags"):
            for element in config.findall(POM + name):
                config.remove(element)  # a coverage limit or a pinned suite would fail the empty test
        if config is configuration:
            # A parent POM can set a coverage limit too, and Maven merges it into this plugin: switch it off.
            coverage = ET.SubElement(config, POM + "coverage")
            ET.SubElement(coverage, POM + "runCoverage").text = "false"
            ET.SubElement(coverage, POM + "failBuild").text = "false"
        variables = config.find(POM + "systemPropertyVariables")
        if variables is None:
            if config is not configuration:
                continue
            variables = ET.SubElement(config, POM + "systemPropertyVariables")
        for key, value in properties.items():
            entry = variables.find(POM + key)
            if entry is None:
                entry = ET.SubElement(variables, POM + key)
            entry.text = value
    tree.write(pom, encoding="UTF-8", xml_declaration=True)


def start(
    project: Path,
    maven: list[str],
    env: str,
    properties: dict[str, str],
    *,
    offline: bool,
    env_property: str = "mule.env",
    timeout: int = TIMEOUT_SECONDS,
) -> dict[str, Any]:
    work = project / "target" / f"project-check-{secrets.token_hex(6)}"
    secret = dict(properties)  # masked in every message; mule.env stays readable
    try:
        work.mkdir(parents=True)
        for name in ("pom.xml", "mule-artifact.json"):
            if (project / name).is_file():
                shutil.copy2(project / name, work / name)
        copy_maven_folder(project, work)
        shutil.copytree(project / "src" / "main", work / "src" / "main")
        if (project / "src" / "test" / "resources").is_dir():  # the test environment's files may live there
            shutil.copytree(project / "src" / "test" / "resources", work / "src" / "test" / "resources")
        (work / "src" / "test" / "munit").mkdir(parents=True)
        (work / "src" / "test" / "munit" / "project-check-start.xml").write_text(START_SUITE, encoding="utf-8")
        _start_pom(work / "pom.xml", {env_property: env, **properties}, project)
        # The secrets also go to the runner, so it masks them before it shortens a message.
        result = run_tests(
            work, maven, offline=offline, check_all_flows=True, test=None, properties=secret, timeout=timeout
        )
    except MavenEnvironmentError as err:
        return {"environment": env, "status": "environment", "message": _masked(str(err), secret)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if result["status"] == "passed":
        return {"environment": env, "status": "started"}
    messages = [_masked(f["message"], secret) for f in result["findings"]]
    status = "environment" if result["status"] == "environment" else "failed"
    return {
        "environment": env,
        "status": status,
        "message": messages[0] if messages else "The application did not start.",
    }


# ---------------------------------------------------------------- main


# The reference of this skill that explains a group of rules, named at the first finding of each rule.
RULE_REFERENCES = (
    (("akv-",), "azure-key-vault.md"),
    (("hcv-",), "hashicorp-vault.md"),
    (("asm-",), "aws-secrets-manager.md"),
    (("secure-", "plain-secret"), "secure-properties.md"),
    (("env-", "yaml-", "file-name", "properties-"), "properties-and-environments.md"),
    (("artifact", "deploy-", "driver-"), "pom-and-artifact.md"),
)


def _point_to_references(findings: list[Finding]) -> None:
    named: set[str] = set()
    for finding in findings:
        page = next((page for prefixes, page in RULE_REFERENCES if finding.rule.startswith(prefixes)), None)
        if page and finding.rule not in named:
            named.add(finding.rule)
            finding.message += f" See references/{page}."


def check(
    project: Path,
    *,
    starts: list[str] | None = None,
    properties: dict[str, str] | None = None,
    maven: list[str] | None = None,
    maven_error: str | None = None,
    offline: bool = False,
    timeout: int = TIMEOUT_SECONDS,
) -> dict[str, Any]:
    configs = _configs(project)
    env_property = environment_property(configs)
    if starts and env_property in (properties or {}):
        raise UsageError(f"--property cannot set {env_property} (use --start)")
    sources, findings, keys = find_sources(project, configs, "${" + env_property + "}")
    reads = _property_reads(project, configs)
    refs = [(key, file, line) for key, _, file, line in reads]
    kinds: dict[str, set[str]] = {}
    for key, kind, _, _ in reads:
        kinds.setdefault(key, set()).add(kind)
    findings += check_unread_configs(project, configs)
    findings += check_sources(project, sources, refs, keys, global_properties(configs), kinds)
    findings += check_no_property_files(project, configs, sources, refs)
    findings += check_connections(project, configs, sources, global_properties(configs))
    settings = _project_settings(project, configs, sources)  # after check_sources has read the files
    findings += check_key_vault(project, configs, refs, settings)
    findings += check_hashicorp_vault(project, configs, refs, settings)
    findings += check_aws_secrets_manager(project, configs, refs, settings)
    findings += check_team_file(project)
    findings += check_secrets_provider(project, configs)
    findings += check_global_property_secrets(project, configs)
    findings += check_deployment_secrets(project)
    findings += check_deployment_target(project)
    findings += check_drivers(project, configs, sources, global_properties(configs))
    findings += check_artifact(project)
    findings += check_runtime(project)
    findings += check_deployment_java(project)
    _point_to_references(findings)
    if maven_error:
        started = [{"environment": env, "status": "environment", "message": maven_error} for env in starts or []]
    else:
        started = [
            start(
                project, maven or [], env, properties or {}, offline=offline, env_property=env_property, timeout=timeout
            )
            for env in starts or []
        ]
    if any(f.severity == "error" for f in findings) or any(s["status"] == "failed" for s in started):
        status = "errors"
    elif any(s["status"] == "environment" for s in started):
        status = "environment"
    else:
        status = "clean"
    return {
        "check": CHECK,
        "status": status,
        "environment_property": env_property,
        "environments": sorted({env for source in sources if not source.static for env in source.files}),
        "files": {
            s.pattern: {env: f.path.relative_to(project).as_posix() for env, f in sorted(s.files.items())}
            for s in sources
        },
        "findings": [f.as_dict() for f in {repr(f): f for f in findings}.values()],
        "starts": started,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the configuration of a Mule 4 project per environment.")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    parser.add_argument("--start", action="append", default=[], metavar="ENV", help="start the application in ENV")
    parser.add_argument("--property", action="append", type=_property, default=[], metavar="KEY=VALUE")
    parser.add_argument(
        "--maven",
        help=(
            "Maven executable (default: ./mvnw, then mvn on PATH; when that mvn is missing or 3.10 or later, "
            "the newest Maven 3.9 in ~/.m2/wrapper/dists or SDKMAN)"
        ),
    )
    parser.add_argument("--offline", action="store_true", help="run Maven in offline mode (-o)")
    add_timeout(parser)
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "pom.xml").is_file():
        parser.error(f"--project: no pom.xml in {project}")
    keys = {key for key, _ in args.property}
    if keys & (RESERVED_PROPERTIES | {"mule.env"}):
        parser.error("--property cannot set mule.env (use --start) or what MUnit controls")
    if args.property and not args.start:
        parser.error("--property is used only with --start")
    maven: list[str] | None = None
    maven_error: str | None = None
    if args.start:
        try:
            maven = select_maven(project, args.maven)
        except MavenEnvironmentError as err:
            maven_error = str(err)
    try:
        result = check(
            project,
            starts=args.start,
            properties=dict(args.property),
            maven=maven,
            maven_error=maven_error,
            offline=args.offline,
            timeout=args.timeout,
        )
    except UsageError as err:
        parser.error(str(err))
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return {"clean": 0, "errors": 1, "environment": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
