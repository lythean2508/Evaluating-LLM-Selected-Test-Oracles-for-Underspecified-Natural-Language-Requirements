migrate((app) => {
  const collection = new Collection({
    type: "base",
    name: "catalog",
    listRule: "",
    viewRule: "",
    createRule: "",
    updateRule: "",
    deleteRule: "",
    fields: [
      { name: "title", type: "text", required: true },
      { name: "category", type: "text", required: true },
    ],
  });
  app.save(collection);
  const record = new Record(collection);
  record.set("id", "catalogold00001");
  record.set("title", "Graph Book");
  record.set("category", "books");
  app.save(record);
});
