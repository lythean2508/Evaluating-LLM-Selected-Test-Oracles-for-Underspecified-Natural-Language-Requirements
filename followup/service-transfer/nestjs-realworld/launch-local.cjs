/* Start the pinned NestJS application module on a private loopback port. */
process.env.TS_NODE_TRANSPILE_ONLY = "1";
const util = require("node:util");
const fs = require("node:fs");
const Module = require("node:module");
const path = require("node:path");
const readline = require("node:readline");
if (typeof util.isNullOrUndefined !== "function") {
  util.isNullOrUndefined = (value) => value === null || value === undefined;
}
require("ts-node/register");
const { NestFactory } = require("@nestjs/core");
const { ApplicationModule } = require("./src/app.module");
const { ArticleService } = require("./src/article/article.service");
const { createHash } = require("node:crypto");
const ts = require("typescript");

const filename = require.resolve("./src/article/article.service.ts");
const originalSource = fs.readFileSync(filename, "utf8");
const originalMethods = Object.getOwnPropertyDescriptors(ArticleService.prototype);
delete originalMethods.constructor;
const compilerOptions = ts.readConfigFile(path.join(__dirname, "tsconfig.json"), ts.sys.readFile);
const settings = ts.convertCompilerOptionsFromJson(compilerOptions.config.compilerOptions, __dirname).options;

function configureMutant(mutation) {
  let source = originalSource;
  let selected = originalMethods;
  if (mutation) {
    if (mutation.file !== "src/article/article.service.ts" || source.split(mutation.original).length !== 2) {
      throw new Error("The functional mutation does not match exactly one upstream handler anchor");
    }
    source = source.replace(mutation.original, () => mutation.mutated);
    const localModule = new Module(filename, module);
    localModule.filename = filename;
    localModule.paths = Module._nodeModulePaths(path.dirname(filename));
    localModule._compile(ts.transpileModule(source, { compilerOptions: settings, fileName: filename }).outputText, filename);
    selected = Object.getOwnPropertyDescriptors(localModule.exports.ArticleService.prototype);
    delete selected.constructor;
    if (Object.keys(selected).sort().join() !== Object.keys(originalMethods).sort().join()) {
      throw new Error("The mutation changed the set of service methods");
    }
  }
  Object.defineProperties(ArticleService.prototype, selected);
  return createHash("sha256").update(source, "utf8").digest("hex");
}

async function startApp(digest) {
  const app = await NestFactory.create(ApplicationModule, { logger: ["error"] });
  app.setGlobalPrefix("api");
  await app.init();
  const server = app.getHttpServer();
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.removeListener("error", reject);
      resolve();
    });
  });
  const address = server.address();
  console.log(`READY ${address.port} ${digest}`);
  return app;
}

async function main() {
  let app;
  const plans = readline.createInterface({ input: process.stdin, terminal: false });
  try {
    for await (const line of plans) {
      if (app) await app.close();
      app = await startApp(configureMutant(JSON.parse(line)));
    }
  } finally {
    if (app) await app.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
