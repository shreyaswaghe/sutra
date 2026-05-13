var dagcomponentfuncs = (window.dashAgGridComponentFunctions =
  window.dashAgGridComponentFunctions || {});

dagcomponentfuncs.RunLink = function (props) {
  var href = props.data && props.data._run_href;
  if (!href) return null;
  return React.createElement(
    "a",
    { href: href, target: "_blank", rel: "noreferrer",
      style: { textDecoration: "none", fontWeight: "600" } },
    "↗"
  );
};
